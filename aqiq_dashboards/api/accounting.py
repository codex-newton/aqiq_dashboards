# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Data source for the Accounting Dashboard page. Everything is aggregated in SQL.
#
# Receivables / payables: Payment Ledger Entry as at the To date, so payments,
#   credit notes, journal entries and unallocated advances are all reflected.
#   Balances are aged per invoice by due date, then summed per party in SQL.
# Income / expenses: GL Entry on Income and Expense accounts in the period,
#   excluding Period Closing Vouchers.
# Cash & bank: GL balance of Bank and Cash accounts as at the To date.
# P&L breakdown: cost of goods sold = Expense accounts of type "Cost of Goods Sold".
# VAT position: output tax on Sales Invoices vs input tax on Purchase Invoices.
# Cash outlook: open invoice balances by due date over the next 30 days.

import frappe
from frappe.utils import add_days, date_diff, flt

from aqiq_dashboards.api.utils import (
	TOP_N,
	cached,
	check_access,
	check_unrestricted,
	company_currency,
	fold_trend,
	parse_range,
	previous_range,
	trend_grain,
	trend_scope,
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
def get_dashboard_data(company, from_date, to_date, period="Monthly", refresh=0, **kwargs):
	check_access("GL Entry", company, dashboard="accounting")
	# lists every debtor and creditor
	check_unrestricted(("Customer", "GL Entry"), ("Supplier", "GL Entry"))
	from_date, to_date, period = parse_range(from_date, to_date, period)
	f = frappe._dict(company=company, from_date=from_date, to_date=to_date)
	return cached("accounting", dict(f, period=period), lambda: build(f, period), refresh)


def build(f, period):
	company, from_date, to_date = f.company, f.from_date, f.to_date
	prev_from, prev_to = previous_range(from_date, to_date, period)
	tf = trend_scope(f, period)
	grain = trend_grain(period, tf.from_date, tf.to_date)

	pl = pl_by_date(company, from_date, to_date)
	prev_pl = pl_totals(company, prev_from, prev_to)
	cash = cash_by_date(company, from_date, to_date)
	prev_collected = collected_total(company, prev_from, prev_to)
	trend_pl = pl if tf is f else pl_by_date(company, tf.from_date, tf.to_date)
	trend_cash = cash if tf is f else cash_by_date(company, tf.from_date, tf.to_date)
	cash_accounts = cash_by_account(company, to_date)

	debtors = open_by_party(company, "Customer", "Receivable", to_date)
	creditors = open_by_party(company, "Supplier", "Payable", to_date)

	income = sum(flt(r.income) for r in pl)
	expense = sum(flt(r.expense) for r in pl)
	receivable = sum(d.outstanding for d in debtors)
	receivable_overdue = sum(d.overdue for d in debtors)
	payable = sum(c.outstanding for c in creditors)
	collected = sum(flt(r.received) for r in cash)
	vat = vat_position(company, from_date, to_date)
	prev_vat = vat_position(company, prev_from, prev_to)

	return {
		"currency": company_currency(company),
		"ratios": ratios(company, from_date, to_date, receivable, payable, collected, receivable_overdue),
		"kpis": {
			"income": income,
			"income_prev": flt(prev_pl.income),
			"expense": expense,
			"expense_prev": flt(prev_pl.expense),
			"profit": income - expense,
			"profit_prev": flt(prev_pl.income) - flt(prev_pl.expense),
			"margin": ((income - expense) / income * 100) if income else 0,
			"cash": flt(sum(flt(r.base_balance) for r in cash_accounts), 2),
			"receivable": receivable,
			"receivable_overdue": receivable_overdue,
			"debtors": len([d for d in debtors if d.outstanding > 0]),
			"payable": payable,
			"payable_overdue": sum(c.overdue for c in creditors),
			"collected": collected,
			"collected_prev": prev_collected,
			"paid_out": sum(flt(r.paid) for r in cash),
			"vat_net": vat["net"],
			"vat_net_prev": prev_vat["net"],
			"vat_output": vat["output"],
			"vat_input": vat["input"],
		},
		"pl_trend": fold_trend(trend_pl, "posting_date", {"income": "income", "expense": "expense", "profit": "profit"},
			tf.from_date, tf.to_date, grain),
		"cash_trend": fold_trend(trend_cash, "posting_date", {"received": "received", "paid": "paid"},
			tf.from_date, tf.to_date, grain),
		"vat_trend": fold_trend(vat_by_date(company, tf.from_date, tf.to_date), "posting_date",
			{"output": "output", "input": "input", "net": "net"}, tf.from_date, tf.to_date, grain),
		"pnl": pnl_breakdown(company, from_date, to_date, income, expense),
		"cash_accounts": cash_accounts,
		"cash_currencies": cash_by_currency(cash_accounts, company),
		"payment_modes": collections_by_mode(company, from_date, to_date),
		"outlook": cash_outlook(company, to_date),
		"receivable_aging": aging_totals(debtors),
		"payable_aging": aging_totals(creditors),
		"top_debtors": with_customer_context(company, from_date, to_date, top_parties(debtors, "Customer")),
		"top_creditors": top_parties(creditors, "Supplier"),
		"top_customers": top_customers_by_sales(company, from_date, to_date, debtors),
		"expense_heads": expense_heads(company, from_date, to_date),
	}


# ---------- P&L breakdown, VAT, cash ----------


def pnl_breakdown(company, from_date, to_date, income, expense):
	"""Revenue -> cost of goods sold -> gross profit -> operating expenses -> net profit."""
	cogs = flt(frappe.db.sql(
		"""
		SELECT SUM(gle.debit - gle.credit)
		FROM `tabGL Entry` gle
		INNER JOIN `tabAccount` acc ON acc.name = gle.account
		WHERE gle.company = %(company)s AND gle.is_cancelled = 0
			AND gle.posting_date BETWEEN %(from_date)s AND %(to_date)s
			AND gle.voucher_type != 'Period Closing Voucher'
			AND acc.root_type = 'Expense' AND acc.account_type = 'Cost of Goods Sold'
		""",
		{"company": company, "from_date": from_date, "to_date": to_date},
	)[0][0])
	gross = income - cogs
	return {
		"revenue": income,
		"cogs": cogs,
		"gross_profit": gross,
		"gross_margin": (gross / income * 100) if income else 0,
		"operating_expenses": expense - cogs,
		"net_profit": income - expense,
	}


VAT_SQL = """
	SELECT posting_date, SUM(output) AS output, SUM(input) AS input, SUM(output) - SUM(input) AS net
	FROM (
		SELECT posting_date, base_total_taxes_and_charges AS output, 0 AS input
		FROM `tabSales Invoice`
		WHERE docstatus = 1 AND company = %(company)s AND posting_date BETWEEN %(from_date)s AND %(to_date)s
		UNION ALL
		SELECT posting_date, 0, base_taxes_and_charges_added
		FROM `tabPurchase Invoice`
		WHERE docstatus = 1 AND company = %(company)s AND posting_date BETWEEN %(from_date)s AND %(to_date)s
	) t
"""


def vat_by_date(company, from_date, to_date):
	return frappe.db.sql(f"{VAT_SQL} GROUP BY posting_date",
		{"company": company, "from_date": from_date, "to_date": to_date}, as_dict=True)


def vat_position(company, from_date, to_date):
	"""Output tax charged on sales vs input tax paid on purchases (credit / debit notes net off)."""
	row = frappe.db.sql(VAT_SQL, {"company": company, "from_date": from_date, "to_date": to_date}, as_dict=True)[0]
	return {"output": flt(row.output), "input": flt(row.input), "net": flt(row.net)}


def cash_by_account(company, to_date):
	"""Every bank and cash account with its balance as at To Date, both in the account's own
	currency (a USD account in USD) and in company currency as booked. Disabled accounts are
	listed only while they still hold a balance."""
	rows = frappe.db.sql(
		"""
		SELECT acc.name AS account, acc.account_name, acc.account_type, acc.account_currency,
			MAX(acc.disabled) AS disabled,
			IFNULL(SUM(gle.debit_in_account_currency - gle.credit_in_account_currency), 0) AS balance,
			IFNULL(SUM(gle.debit - gle.credit), 0) AS base_balance
		FROM `tabAccount` acc
		LEFT JOIN `tabGL Entry` gle
			ON gle.account = acc.name AND gle.is_cancelled = 0 AND gle.posting_date <= %(to_date)s
		WHERE acc.company = %(company)s AND acc.is_group = 0 AND acc.account_type IN ('Bank', 'Cash')
		GROUP BY acc.name, acc.account_name, acc.account_type, acc.account_currency
		HAVING MAX(acc.disabled) = 0 OR ABS(SUM(gle.debit - gle.credit)) > 0.005
		""",
		{"company": company, "to_date": to_date},
		as_dict=True,
	)
	default = company_currency(company)
	for r in rows:
		r.account_currency = r.account_currency or default
		r.balance = flt(r.balance, 2)
		r.base_balance = flt(r.base_balance, 2)
	# company currency first, then the others alphabetically; largest balance first within each
	rows.sort(key=lambda r: (r.account_currency != default, r.account_currency, -r.base_balance))
	return rows


def cash_by_currency(accounts, company):
	"""Bank and cash totals per account currency, with the company-currency equivalent."""
	default = company_currency(company)
	out = {}
	for r in accounts:
		c = out.setdefault(r.account_currency, frappe._dict(
			currency=r.account_currency, balance=0.0, base_balance=0.0, accounts=0, is_company_currency=r.account_currency == default))
		c.balance += flt(r.balance)
		c.base_balance += flt(r.base_balance)
		c.accounts += 1
	totals = sorted(out.values(), key=lambda c: (not c.is_company_currency, c.currency))
	for c in totals:
		c.balance, c.base_balance = flt(c.balance, 2), flt(c.base_balance, 2)
	return totals


def collections_by_mode(company, from_date, to_date):
	rows = frappe.db.sql(
		"""
		SELECT IFNULL(NULLIF(mode_of_payment, ''), 'Not set') AS label, SUM(base_received_amount) AS value
		FROM `tabPayment Entry`
		WHERE docstatus = 1 AND company = %(company)s AND payment_type = 'Receive'
			AND posting_date BETWEEN %(from_date)s AND %(to_date)s
		GROUP BY label
		ORDER BY value DESC
		""",
		{"company": company, "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)
	return {"labels": [r.label for r in rows], "values": [flt(r.value, 2) for r in rows]}


OUTLOOK_BANDS = (("Overdue", None, 0), ("Next 7 days", 1, 7), ("8–14 days", 8, 14), ("15–21 days", 15, 21), ("22–30 days", 22, 30))


def cash_outlook(company, to_date):
	"""Money due in (open receivables) and out (open payables) by due date, as at to_date."""
	out = {"labels": [b[0] for b in OUTLOOK_BANDS], "in": [], "out": []}
	for key, party_type, account_type in (("in", "Customer", "Receivable"), ("out", "Supplier", "Payable")):
		values = {"company": company, "party_type": party_type, "account_type": account_type, "to_date": to_date}
		ple_where = """
			company = %(company)s AND party_type = %(party_type)s AND account_type = %(account_type)s
			AND delinked = 0 AND posting_date <= %(to_date)s
		"""
		total = flt(frappe.db.sql(f"SELECT SUM(amount) FROM `tabPayment Ledger Entry` WHERE {ple_where}", values)[0][0])
		values["sign"] = -1 if total < 0 else 1
		values["end"] = add_days(to_date, 30)
		row = frappe.db.sql(
			f"""
			SELECT
				SUM(CASE WHEN v.due < 1 THEN v.bal ELSE 0 END) AS b0,
				SUM(CASE WHEN v.due BETWEEN 1 AND 7 THEN v.bal ELSE 0 END) AS b1,
				SUM(CASE WHEN v.due BETWEEN 8 AND 14 THEN v.bal ELSE 0 END) AS b2,
				SUM(CASE WHEN v.due BETWEEN 15 AND 21 THEN v.bal ELSE 0 END) AS b3,
				SUM(CASE WHEN v.due BETWEEN 22 AND 30 THEN v.bal ELSE 0 END) AS b4
			FROM (
				SELECT SUM(amount) * %(sign)s AS bal,
					DATEDIFF(COALESCE(MAX(due_date), MIN(posting_date)), %(to_date)s) AS due
				FROM `tabPayment Ledger Entry`
				WHERE {ple_where}
				GROUP BY party, against_voucher_type, against_voucher_no
				HAVING SUM(amount) * %(sign)s > 0.005
			) v
			""",
			values,
			as_dict=True,
		)[0]
		out[key] = [flt(row[f"b{i}"], 2) for i in range(len(OUTLOOK_BANDS))]
	return out


# ---------- ratios ----------


def ratios(company, from_date, to_date, receivable, payable, collected, overdue):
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

PL_SELECT = """
	SUM(CASE WHEN acc.root_type = 'Income' THEN gle.credit - gle.debit ELSE 0 END) AS income,
	SUM(CASE WHEN acc.root_type = 'Expense' THEN gle.debit - gle.credit ELSE 0 END) AS expense
"""
PL_WHERE = """
	gle.company = %(company)s
	AND gle.is_cancelled = 0
	AND gle.posting_date BETWEEN %(from_date)s AND %(to_date)s
	AND gle.voucher_type != 'Period Closing Voucher'
	AND acc.root_type IN ('Income', 'Expense')
"""


def pl_by_date(company, from_date, to_date):
	rows = frappe.db.sql(
		f"""
		SELECT gle.posting_date, {PL_SELECT}
		FROM `tabGL Entry` gle
		INNER JOIN `tabAccount` acc ON acc.name = gle.account
		WHERE {PL_WHERE}
		GROUP BY gle.posting_date
		""",
		{"company": company, "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)
	for r in rows:
		r.profit = flt(r.income) - flt(r.expense)
	return rows


def pl_totals(company, from_date, to_date):
	return frappe.db.sql(
		f"""
		SELECT {PL_SELECT}
		FROM `tabGL Entry` gle
		INNER JOIN `tabAccount` acc ON acc.name = gle.account
		WHERE {PL_WHERE}
		""",
		{"company": company, "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)[0]


def expense_heads(company, from_date, to_date, top=TOP_N):
	return frappe.db.sql(
		f"""
		SELECT acc.name AS account, acc.account_name, SUM(gle.debit - gle.credit) AS amount,
			SUM(gle.debit - gle.credit) / SUM(SUM(gle.debit - gle.credit)) OVER () * 100 AS share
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
		LIMIT {int(top)}
		""",
		{"company": company, "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)


# ---------- cash ----------


def cash_balance(company, to_date):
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


def cash_by_date(company, from_date, to_date):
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


def collected_total(company, from_date, to_date):
	return flt(frappe.db.sql(
		"""
		SELECT SUM(base_received_amount) FROM `tabPayment Entry`
		WHERE docstatus = 1 AND company = %(company)s AND payment_type = 'Receive'
			AND posting_date BETWEEN %(from_date)s AND %(to_date)s
		""",
		{"company": company, "from_date": from_date, "to_date": to_date},
	)[0][0])


# ---------- receivables / payables ----------


def open_by_party(company, party_type, account_type, to_date):
	"""Outstanding per party as at to_date, aged by invoice due date, all in SQL."""
	values = {"company": company, "party_type": party_type, "account_type": account_type, "to_date": to_date}
	ple_where = """
		company = %(company)s AND party_type = %(party_type)s AND account_type = %(account_type)s
		AND delinked = 0 AND posting_date <= %(to_date)s
	"""

	# Invoices are stored positive for both receivables and payables; guard the
	# opposite convention so the dashboard never shows inverted totals.
	total = flt(frappe.db.sql(f"SELECT SUM(amount) FROM `tabPayment Ledger Entry` WHERE {ple_where}", values)[0][0])
	values["sign"] = -1 if total < 0 else 1

	return frappe.db.sql(
		f"""
		SELECT
			v.party,
			SUM(v.bal) AS outstanding,
			SUM(CASE WHEN v.bal > 0 AND v.days > 0 THEN v.bal ELSE 0 END) AS overdue,
			SUM(CASE WHEN v.bal < 0 THEN v.bal ELSE 0 END) AS unallocated,
			SUM(CASE WHEN v.bal > 0 THEN 1 ELSE 0 END) AS invoices,
			MAX(CASE WHEN v.bal > 0 AND v.days > 0 THEN v.days ELSE 0 END) AS oldest_days,
			SUM(CASE WHEN v.bal > 0 AND v.days <= 0 THEN v.bal ELSE 0 END) AS current,
			SUM(CASE WHEN v.bal > 0 AND v.days BETWEEN 1 AND 30 THEN v.bal ELSE 0 END) AS d30,
			SUM(CASE WHEN v.bal > 0 AND v.days BETWEEN 31 AND 60 THEN v.bal ELSE 0 END) AS d60,
			SUM(CASE WHEN v.bal > 0 AND v.days BETWEEN 61 AND 90 THEN v.bal ELSE 0 END) AS d90,
			SUM(CASE WHEN v.bal > 0 AND v.days > 90 THEN v.bal ELSE 0 END) AS d90p
		FROM (
			SELECT
				party,
				SUM(amount) * %(sign)s AS bal,
				DATEDIFF(%(to_date)s, COALESCE(MAX(due_date), MIN(posting_date))) AS days
			FROM `tabPayment Ledger Entry`
			WHERE {ple_where}
			GROUP BY party, against_voucher_type, against_voucher_no
			HAVING ABS(SUM(amount)) > 0.005
		) v
		GROUP BY v.party
		""",
		values,
		as_dict=True,
	)


def aging_totals(parties):
	# bucket columns only hold open (positive) invoice balances, so every party counts,
	# including one whose credits exceed its open invoices
	totals = {k: sum(flt(p[k]) for p in parties) for k, _l in AGING}
	grand = sum(totals.values()) or 1
	return [{"key": k, "label": label, "amount": totals[k], "share": totals[k] / grand * 100} for k, label in AGING]


def top_parties(parties, party_type, top=TOP_N):
	rows = sorted([p for p in parties if flt(p.outstanding) > 0], key=lambda p: flt(p.outstanding), reverse=True)[:top]
	if not rows:
		return rows
	name_field = "customer_name" if party_type == "Customer" else "supplier_name"
	names = dict(frappe.get_all(party_type, filters={"name": ["in", [r.party for r in rows]]},
		fields=["name", name_field], as_list=True))
	for r in rows:
		r.party_name = names.get(r.party) or r.party
	return rows


def with_customer_context(company, from_date, to_date, parties):
	"""Sales in the period and credit limit for the listed customers."""
	if not parties:
		return parties
	customers = tuple(p.party for p in parties)
	sales = dict(frappe.db.sql(
		"""
		SELECT customer, SUM(base_grand_total) FROM `tabSales Invoice`
		WHERE docstatus = 1 AND is_return = 0 AND company = %(company)s
			AND posting_date BETWEEN %(from_date)s AND %(to_date)s AND customer IN %(customers)s
		GROUP BY customer
		""",
		{"company": company, "from_date": from_date, "to_date": to_date, "customers": customers},
	))
	limits = dict(frappe.db.sql(
		"""
		SELECT parent, credit_limit FROM `tabCustomer Credit Limit`
		WHERE parenttype = 'Customer' AND company = %(company)s AND parent IN %(customers)s
		""",
		{"company": company, "customers": customers},
	))
	for p in parties:
		p.sales = flt(sales.get(p.party))
		p.credit_limit = flt(limits.get(p.party))
	return parties


def customers_over_limit(company, debtors):
	owing = {d.party: flt(d.outstanding) for d in debtors if flt(d.outstanding) > 0}
	if not owing:
		return []
	limits = frappe.db.sql(
		"""
		SELECT parent, credit_limit FROM `tabCustomer Credit Limit`
		WHERE parenttype = 'Customer' AND company = %(company)s AND credit_limit > 0 AND parent IN %(customers)s
		""",
		{"company": company, "customers": tuple(owing)},
	)
	return [{"customer": c, "excess": owing[c] - flt(limit)} for c, limit in limits if owing[c] > flt(limit)]


def top_customers_by_sales(company, from_date, to_date, debtors, top=TOP_N):
	rows = frappe.db.sql(
		f"""
		SELECT
			customer,
			MAX(customer_name) AS customer_name,
			SUM(CASE WHEN is_return = 0 THEN base_grand_total ELSE 0 END) AS sales,
			COUNT(DISTINCT CASE WHEN is_return = 0 THEN name END) AS invoices
		FROM `tabSales Invoice`
		WHERE docstatus = 1 AND company = %(company)s
			AND posting_date BETWEEN %(from_date)s AND %(to_date)s
		GROUP BY customer
		ORDER BY sales DESC
		LIMIT {int(top)}
		""",
		{"company": company, "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)
	owed = {d.party: flt(d.outstanding) for d in debtors}
	for r in rows:
		r.outstanding = owed.get(r.customer, 0)
	return rows
