# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Data source for the Accounting Dashboard page.
#
# Receivables / payables: Payment Ledger Entry as at the To date, so payments,
#   credit notes, journal entries and unallocated advances are all reflected.
# Income / expenses: GL Entry on Income and Expense accounts in the period,
#   excluding Period Closing Vouchers.
# Cash & bank: GL balance of Bank and Cash accounts as at the To date.
# Withholding: amounts posted to withholding accounts, i.e. accounts listed on
#   any Tax Withholding Category for the company, or whose name contains
#   "withholding" / "WHT". Sources: Payment Entry deductions, Payment Entry
#   advance taxes, and tax rows on Sales and Purchase Invoices.

import frappe
from frappe.utils import date_diff, flt

from aqiq_dashboards.api.utils import (
	TOP_N,
	bucket,
	check_access,
	company_currency,
	empty_buckets,
	parse_range,
	previous_range,
	trend_payload,
)

# labels are translated on the client
AGING = (
	("current", "Not Due"),
	("d30", "1–30 days"),
	("d60", "31–60 days"),
	("d90", "61–90 days"),
	("d90p", "90+ days"),
)


@frappe.whitelist()
def get_dashboard_data(company, from_date, to_date, period="Monthly", **kwargs):
	check_access("GL Entry")
	from_date, to_date, period = parse_range(from_date, to_date, period)
	prev_from, prev_to = previous_range(from_date, to_date)

	pl = _pl_by_date(company, from_date, to_date)
	prev_pl = _pl_by_date(company, prev_from, prev_to)
	cash = _cash_by_date(company, from_date, to_date)
	prev_cash = _cash_by_date(company, prev_from, prev_to)

	receivables = _open_items(company, "Customer", "Receivable", to_date)
	payables = _open_items(company, "Supplier", "Payable", to_date)
	debtors = _by_party(receivables, "Customer")
	creditors = _by_party(payables, "Supplier")

	wh_accounts = _withholding_accounts(company)
	wh_customers = _withholding_customers(company, from_date, to_date, wh_accounts)
	wh_suppliers = _withholding_suppliers(company, from_date, to_date, wh_accounts)

	income = sum(flt(r.income) for r in pl)
	expense = sum(flt(r.expense) for r in pl)
	receivable = sum(d["outstanding"] for d in debtors)
	payable = sum(c["outstanding"] for c in creditors)
	collected = sum(flt(r.received) for r in cash)
	ratios = _ratios(company, from_date, to_date, receivable, payable, collected,
		sum(d["overdue"] for d in debtors))

	return {
		"currency": company_currency(company),
		"ratios": ratios,
		"kpis": {
			"income": income,
			"income_prev": sum(flt(r.income) for r in prev_pl),
			"expense": expense,
			"expense_prev": sum(flt(r.expense) for r in prev_pl),
			"profit": income - expense,
			"margin": ((income - expense) / income * 100) if income else 0,
			"cash": _cash_balance(company, to_date),
			"receivable": receivable,
			"receivable_overdue": sum(d["overdue"] for d in debtors),
			"debtors": len([d for d in debtors if d["outstanding"] > 0]),
			"payable": payable,
			"payable_overdue": sum(c["overdue"] for c in creditors),
			"collected": collected,
			"collected_prev": sum(flt(r.received) for r in prev_cash),
			"paid_out": sum(flt(r.paid) for r in cash),
			"wh_customers": sum(w["amount"] for w in wh_customers),
			"wh_suppliers": sum(w["amount"] for w in wh_suppliers),
			"wh_configured": bool(wh_accounts),
		},
		"pl_trend": _pl_trend(pl, from_date, to_date, period),
		"cash_trend": _cash_trend(cash, from_date, to_date, period),
		"receivable_aging": _aging_totals(debtors),
		"payable_aging": _aging_totals(creditors),
		"top_debtors": _with_sales(company, from_date, to_date, sorted(debtors, key=lambda d: d["outstanding"], reverse=True)[:TOP_N]),
		"top_creditors": sorted(creditors, key=lambda d: d["outstanding"], reverse=True)[:TOP_N],
		"top_customers": _top_customers_by_sales(company, from_date, to_date, debtors),
		"expense_heads": _expense_heads(company, from_date, to_date),
		"wh_customers": wh_customers[:TOP_N],
		"wh_suppliers": wh_suppliers[:TOP_N],
	}


# ---------- ratios ----------


def _ratios(company, from_date, to_date, receivable, payable, collected, overdue):
	"""Days sales / payables outstanding, collection rate and overdue share for the period."""
	days = date_diff(to_date, from_date) + 1
	values = {"company": company, "from_date": from_date, "to_date": to_date}
	sales = flt(frappe.db.sql(
		"""SELECT SUM(base_grand_total) FROM `tabSales Invoice`
		WHERE docstatus = 1 AND company = %(company)s AND posting_date BETWEEN %(from_date)s AND %(to_date)s""",
		values,
	)[0][0])
	purchases = flt(frappe.db.sql(
		"""SELECT SUM(base_grand_total) FROM `tabPurchase Invoice`
		WHERE docstatus = 1 AND company = %(company)s AND posting_date BETWEEN %(from_date)s AND %(to_date)s""",
		values,
	)[0][0])
	return {
		"days": days,
		"sales": sales,
		"purchases": purchases,
		"dso": (receivable / sales * days) if sales > 0 else None,
		"dpo": (payable / purchases * days) if purchases > 0 else None,
		"collection_rate": (collected / sales * 100) if sales > 0 else None,
		"overdue_share": (overdue / receivable * 100) if receivable > 0 else None,
	}


# ---------- profit & loss ----------


def _pl_by_date(company, from_date, to_date):
	return frappe.db.sql(
		"""
		SELECT
			gle.posting_date,
			SUM(CASE WHEN acc.root_type = 'Income' THEN gle.credit - gle.debit ELSE 0 END) AS income,
			SUM(CASE WHEN acc.root_type = 'Expense' THEN gle.debit - gle.credit ELSE 0 END) AS expense
		FROM `tabGL Entry` gle
		INNER JOIN `tabAccount` acc ON acc.name = gle.account
		WHERE gle.company = %(company)s
			AND gle.is_cancelled = 0
			AND gle.posting_date BETWEEN %(from_date)s AND %(to_date)s
			AND gle.voucher_type != 'Period Closing Voucher'
			AND acc.root_type IN ('Income', 'Expense')
		GROUP BY gle.posting_date
		""",
		{"company": company, "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)


def _pl_trend(pl, from_date, to_date, period):
	series = ("income", "expense", "profit")
	buckets = empty_buckets(from_date, to_date, period, series)
	for r in pl:
		b = buckets.get(bucket(r.posting_date, period)[0])
		if b:
			b["income"] += flt(r.income)
			b["expense"] += flt(r.expense)
			b["profit"] += flt(r.income) - flt(r.expense)
	return trend_payload(buckets, series)


def _expense_heads(company, from_date, to_date):
	rows = frappe.db.sql(
		"""
		SELECT acc.name AS account, acc.account_name, SUM(gle.debit - gle.credit) AS amount
		FROM `tabGL Entry` gle
		INNER JOIN `tabAccount` acc ON acc.name = gle.account
		WHERE gle.company = %(company)s
			AND gle.is_cancelled = 0
			AND gle.posting_date BETWEEN %(from_date)s AND %(to_date)s
			AND gle.voucher_type != 'Period Closing Voucher'
			AND acc.root_type = 'Expense'
		GROUP BY acc.name, acc.account_name
		HAVING SUM(gle.debit - gle.credit) > 0
		ORDER BY amount DESC
		""",
		{"company": company, "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)
	total = sum(flt(r.amount) for r in rows) or 1
	for r in rows:
		r.share = flt(r.amount) / total * 100
	return rows[:TOP_N]


# ---------- cash ----------


def _cash_balance(company, to_date):
	return flt(
		frappe.db.sql(
			"""
			SELECT SUM(gle.debit - gle.credit)
			FROM `tabGL Entry` gle
			INNER JOIN `tabAccount` acc ON acc.name = gle.account
			WHERE gle.company = %(company)s
				AND gle.is_cancelled = 0
				AND gle.posting_date <= %(to_date)s
				AND acc.account_type IN ('Bank', 'Cash')
			""",
			{"company": company, "to_date": to_date},
		)[0][0]
	)


def _cash_by_date(company, from_date, to_date):
	return frappe.db.sql(
		"""
		SELECT
			posting_date,
			SUM(CASE WHEN payment_type = 'Receive' THEN base_received_amount ELSE 0 END) AS received,
			SUM(CASE WHEN payment_type = 'Pay' THEN base_paid_amount ELSE 0 END) AS paid
		FROM `tabPayment Entry`
		WHERE docstatus = 1
			AND company = %(company)s
			AND posting_date BETWEEN %(from_date)s AND %(to_date)s
			AND payment_type IN ('Receive', 'Pay')
		GROUP BY posting_date
		""",
		{"company": company, "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)


def _cash_trend(cash, from_date, to_date, period):
	series = ("received", "paid")
	buckets = empty_buckets(from_date, to_date, period, series)
	for r in cash:
		b = buckets.get(bucket(r.posting_date, period)[0])
		if b:
			b["received"] += flt(r.received)
			b["paid"] += flt(r.paid)
	return trend_payload(buckets, series)


# ---------- receivables / payables ----------


def _open_items(company, party_type, account_type, to_date):
	"""Balance per invoice (or unallocated payment) as at to_date."""
	rows = frappe.db.sql(
		"""
		SELECT
			party,
			against_voucher_type,
			against_voucher_no,
			SUM(amount) AS balance,
			MAX(due_date) AS due_date,
			MIN(posting_date) AS posting_date
		FROM `tabPayment Ledger Entry`
		WHERE company = %(company)s
			AND party_type = %(party_type)s
			AND account_type = %(account_type)s
			AND delinked = 0
			AND posting_date <= %(to_date)s
		GROUP BY party, against_voucher_type, against_voucher_no
		HAVING ABS(SUM(amount)) > 0.005
		""",
		{"company": company, "party_type": party_type, "account_type": account_type, "to_date": to_date},
		as_dict=True,
	)

	# Invoices are stored positive for both receivables and payables. Guard
	# against the opposite convention so the dashboard never shows inverted totals.
	if rows and sum(flt(r.balance) for r in rows) < 0:
		for r in rows:
			r.balance = -flt(r.balance)

	for r in rows:
		r.days = date_diff(to_date, r.due_date or r.posting_date)
	return rows


def _age_key(days):
	if days <= 0:
		return "current"
	if days <= 30:
		return "d30"
	if days <= 60:
		return "d60"
	if days <= 90:
		return "d90"
	return "d90p"


def _by_party(items, party_type):
	agg = {}
	for r in items:
		a = agg.setdefault(
			r.party,
			{"party": r.party, "outstanding": 0, "overdue": 0, "unallocated": 0, "invoices": 0, "oldest_days": 0,
			 **{k: 0 for k, _l in AGING}},
		)
		bal = flt(r.balance)
		a["outstanding"] += bal
		if bal < 0:
			a["unallocated"] += bal  # advances / unallocated payments
			continue
		a["invoices"] += 1
		a[_age_key(r.days)] += bal
		if r.days > 0:
			a["overdue"] += bal
			a["oldest_days"] = max(a["oldest_days"], r.days)

	name_field = "customer_name" if party_type == "Customer" else "supplier_name"
	names = dict(
		frappe.get_all(party_type, filters={"name": ["in", list(agg)]}, fields=["name", name_field], as_list=True)
	) if agg else {}
	for a in agg.values():
		a["party_name"] = names.get(a["party"]) or a["party"]
	return list(agg.values())


def _aging_totals(parties):
	positive = [p for p in parties if p["outstanding"] > 0]
	totals = {k: sum(p[k] for p in positive) for k, _l in AGING}
	grand = sum(totals.values()) or 1
	return [{"key": k, "label": label, "amount": totals[k], "share": totals[k] / grand * 100} for k, label in AGING]


def _with_sales(company, from_date, to_date, parties):
	if not parties:
		return parties
	sales = dict(
		frappe.db.sql(
			"""
			SELECT customer, SUM(base_grand_total)
			FROM `tabSales Invoice`
			WHERE docstatus = 1 AND is_return = 0 AND company = %(company)s
				AND posting_date BETWEEN %(from_date)s AND %(to_date)s
				AND customer IN %(customers)s
			GROUP BY customer
			""",
			{"company": company, "from_date": from_date, "to_date": to_date,
			 "customers": tuple(p["party"] for p in parties)},
		)
	)
	credit_limits = dict(
		frappe.db.sql(
			"""
			SELECT parent, credit_limit FROM `tabCustomer Credit Limit`
			WHERE parenttype = 'Customer' AND company = %(company)s AND parent IN %(customers)s
			""",
			{"company": company, "customers": tuple(p["party"] for p in parties)},
		)
	)
	for p in parties:
		p["sales"] = flt(sales.get(p["party"]))
		p["credit_limit"] = flt(credit_limits.get(p["party"]))
	return parties


def _top_customers_by_sales(company, from_date, to_date, debtors):
	rows = frappe.db.sql(
		"""
		SELECT
			customer,
			customer_name,
			SUM(CASE WHEN is_return = 0 THEN base_grand_total ELSE 0 END) AS sales,
			SUM(CASE WHEN is_return = 1 THEN -base_grand_total ELSE 0 END) AS returns,
			COUNT(DISTINCT CASE WHEN is_return = 0 THEN name END) AS invoices
		FROM `tabSales Invoice`
		WHERE docstatus = 1 AND company = %(company)s
			AND posting_date BETWEEN %(from_date)s AND %(to_date)s
		GROUP BY customer, customer_name
		ORDER BY sales DESC
		LIMIT %(limit)s
		""",
		{"company": company, "from_date": from_date, "to_date": to_date, "limit": TOP_N},
		as_dict=True,
	)
	owed = {d["party"]: d["outstanding"] for d in debtors}
	total = sum(flt(r.sales) for r in rows) or 1
	for r in rows:
		r.outstanding = flt(owed.get(r.customer))
		r.share = flt(r.sales) / total * 100
	return rows


# ---------- withholding ----------


def _withholding_accounts(company):
	accounts = set(
		frappe.get_all("Tax Withholding Account", filters={"company": company}, pluck="account")
	)
	accounts.update(
		frappe.db.sql_list(
			"""
			SELECT name FROM `tabAccount`
			WHERE company = %(company)s AND is_group = 0
				AND (account_name LIKE '%%withholding%%' OR account_name LIKE '%%WHT%%')
			""",
			{"company": company},
		)
	)
	return tuple(a for a in accounts if a)


def _rank_withholding(rows, party_type):
	agg = {}
	for r in rows:
		a = agg.setdefault(r.party, {"party": r.party, "amount": 0, "docs": set()})
		a["amount"] += abs(flt(r.amount))
		a["docs"].add(r.voucher)

	name_field = "customer_name" if party_type == "Customer" else "supplier_name"
	names = dict(
		frappe.get_all(party_type, filters={"name": ["in", list(agg)]}, fields=["name", name_field], as_list=True)
	) if agg else {}

	out = [
		{"party": a["party"], "party_name": names.get(a["party"]) or a["party"], "amount": a["amount"], "docs": len(a["docs"])}
		for a in agg.values()
	]
	return sorted(out, key=lambda a: a["amount"], reverse=True)


def _pe_withholding(company, from_date, to_date, accounts, party_type):
	"""Payment Entry deductions and advance tax rows on withholding accounts."""
	values = {"company": company, "from_date": from_date, "to_date": to_date, "accounts": accounts, "party_type": party_type}
	rows = frappe.db.sql(
		"""
		SELECT pe.party, pe.name AS voucher, ped.amount
		FROM `tabPayment Entry Deduction` ped
		INNER JOIN `tabPayment Entry` pe ON pe.name = ped.parent
		WHERE pe.docstatus = 1 AND pe.company = %(company)s AND pe.party_type = %(party_type)s
			AND pe.posting_date BETWEEN %(from_date)s AND %(to_date)s
			AND ped.account IN %(accounts)s
		""",
		values,
		as_dict=True,
	)
	if frappe.db.table_exists("Advance Taxes and Charges"):
		rows += frappe.db.sql(
			"""
			SELECT pe.party, pe.name AS voucher, atc.base_tax_amount AS amount
			FROM `tabAdvance Taxes and Charges` atc
			INNER JOIN `tabPayment Entry` pe ON pe.name = atc.parent AND atc.parenttype = 'Payment Entry'
			WHERE pe.docstatus = 1 AND pe.company = %(company)s AND pe.party_type = %(party_type)s
				AND pe.posting_date BETWEEN %(from_date)s AND %(to_date)s
				AND atc.account_head IN %(accounts)s
			""",
			values,
			as_dict=True,
		)
	return rows


def _withholding_customers(company, from_date, to_date, accounts):
	"""Tax withheld by customers when paying us (withholding VAT / income tax)."""
	if not accounts:
		return []
	rows = _pe_withholding(company, from_date, to_date, accounts, "Customer")
	rows += frappe.db.sql(
		"""
		SELECT si.customer AS party, si.name AS voucher, stc.base_tax_amount_after_discount_amount AS amount
		FROM `tabSales Taxes and Charges` stc
		INNER JOIN `tabSales Invoice` si ON si.name = stc.parent AND stc.parenttype = 'Sales Invoice'
		WHERE si.docstatus = 1 AND si.company = %(company)s
			AND si.posting_date BETWEEN %(from_date)s AND %(to_date)s
			AND stc.account_head IN %(accounts)s
		""",
		{"company": company, "from_date": from_date, "to_date": to_date, "accounts": accounts},
		as_dict=True,
	)
	return _rank_withholding(rows, "Customer")


def _withholding_suppliers(company, from_date, to_date, accounts):
	"""Tax we withheld from suppliers (payable to the tax authority)."""
	if not accounts:
		return []
	rows = _pe_withholding(company, from_date, to_date, accounts, "Supplier")
	rows += frappe.db.sql(
		"""
		SELECT pi.supplier AS party, pi.name AS voucher, ptc.base_tax_amount_after_discount_amount AS amount
		FROM `tabPurchase Taxes and Charges` ptc
		INNER JOIN `tabPurchase Invoice` pi ON pi.name = ptc.parent AND ptc.parenttype = 'Purchase Invoice'
		WHERE pi.docstatus = 1 AND pi.company = %(company)s
			AND pi.posting_date BETWEEN %(from_date)s AND %(to_date)s
			AND ptc.account_head IN %(accounts)s
		""",
		{"company": company, "from_date": from_date, "to_date": to_date, "accounts": accounts},
		as_dict=True,
	)
	return _rank_withholding(rows, "Supplier")
