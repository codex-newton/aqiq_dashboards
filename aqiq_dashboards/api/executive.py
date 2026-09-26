# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Data source for the Executive Dashboard page (CEOs, directors, managers).
#
# Every figure is produced by the same functions the Procurement, Stock, Sales
# and Accounting dashboards use, so the executive view always agrees with the
# module views it links to.

import frappe
from frappe import _
from frappe.utils import date_diff, flt, nowdate

from aqiq_dashboards.api import accounting, procurement, sales, stock
from aqiq_dashboards.api.utils import (
	bucket,
	company_currency,
	empty_buckets,
	parse_range,
	previous_range,
	rank_items,
	trend_payload,
)

TOP = 5
EXECUTIVE_ROLES = ("System Manager", "Accounts Manager", "Sales Manager", "Purchase Manager", "Stock Manager")


@frappe.whitelist()
def get_dashboard_data(company, from_date, to_date, period="Monthly", **kwargs):
	# a cross-module view: limited to manager roles rather than per-doctype read access
	frappe.only_for(EXECUTIVE_ROLES)
	from_date, to_date, period = parse_range(from_date, to_date, period)
	prev_from, prev_to = previous_range(from_date, to_date)
	days = date_diff(to_date, from_date) + 1

	f = frappe._dict(company=company, from_date=from_date, to_date=to_date,
		customer=None, supplier=None, item_group=None, warehouse=None)
	prev = frappe._dict(f, from_date=prev_from, to_date=prev_to)

	# ---- sales
	s_lines = sales.get_sales_lines(f)
	s_sales = [r for r in s_lines if not r.is_return]
	s_returns = [r for r in s_lines if r.is_return]
	s_prev_lines = sales.get_sales_lines(prev)
	s_prev = [r for r in s_prev_lines if not r.is_return]
	s_kpi = sales._kpis(f, s_sales, s_returns, s_prev)
	s_prev_net = sum(flt(r.net_amount) for r in s_prev_lines)
	top_sold, _unused = rank_items(s_sales, top=TOP)

	# ---- procurement
	p_lines = procurement._lines(company, from_date, to_date, None, None)
	p_buys = [r for r in p_lines if not r.is_return]
	p_returns = [r for r in p_lines if r.is_return]
	p_prev = [r for r in procurement._lines(company, prev_from, prev_to, None, None) if not r.is_return]
	p_kpi = procurement._kpis(company, p_buys, p_returns, p_prev, None)
	top_bought, _unused = rank_items(p_buys, doc_field="purchase_invoice", top=TOP)

	# ---- stock
	position = stock.bin_position(f)
	stock_daily = stock.movement_by_date(f)
	reorder = stock.reorder_alerts(f)
	slow = stock._slow_movers(f, position)
	transfers = stock.transfer_lines(f)
	stock_value = sum(flt(p.stock_value) for p in position)
	stock_out = sum(flt(r.out_value) for r in stock_daily)
	daily_out = stock_out / days if days else 0

	# ---- accounting
	pl = accounting._pl_by_date(company, from_date, to_date)
	prev_pl = accounting._pl_by_date(company, prev_from, prev_to)
	cash_moves = accounting._cash_by_date(company, from_date, to_date)
	prev_cash_moves = accounting._cash_by_date(company, prev_from, prev_to)
	debtors = accounting._by_party(accounting._open_items(company, "Customer", "Receivable", to_date), "Customer")
	creditors = accounting._by_party(accounting._open_items(company, "Supplier", "Payable", to_date), "Supplier")
	wh_accounts = accounting._withholding_accounts(company)

	income = sum(flt(r.income) for r in pl)
	expense = sum(flt(r.expense) for r in pl)
	prev_income = sum(flt(r.income) for r in prev_pl)
	prev_expense = sum(flt(r.expense) for r in prev_pl)
	receivable = sum(d["outstanding"] for d in debtors)
	receivable_overdue = sum(d["overdue"] for d in debtors)
	payable = sum(c["outstanding"] for c in creditors)
	payable_overdue = sum(c["overdue"] for c in creditors)
	collected = sum(flt(r.received) for r in cash_moves)
	ratios = accounting._ratios(company, from_date, to_date, receivable, payable, collected, receivable_overdue)

	kpis = {
		"sales": s_kpi["total"],
		"sales_prev": s_kpi["total_prev"],
		"net_sales": s_kpi["net_sales"],
		"net_sales_prev": s_prev_net,
		"gross_profit": s_kpi["gross_profit"],
		"gross_margin": s_kpi["gross_margin"],
		"income": income,
		"expense": expense,
		"expense_prev": prev_expense,
		"profit": income - expense,
		"profit_prev": prev_income - prev_expense,
		"net_margin": ((income - expense) / income * 100) if income else 0,
		"cash": accounting._cash_balance(company, to_date),
		"receivable": receivable,
		"receivable_overdue": receivable_overdue,
		"payable": payable,
		"payable_overdue": payable_overdue,
		"collected": collected,
		"collected_prev": sum(flt(r.received) for r in prev_cash_moves),
		"purchases": p_kpi["total"],
		"purchases_prev": p_kpi["total_prev"],
		"stock_value": stock_value,
		"skus": len([p for p in position if flt(p.actual_qty) > 0]),
		"invoices": s_kpi["invoices"],
		"customers": s_kpi["customers"],
		"new_customers": s_kpi["new_customers"],
		"sales_return_rate": s_kpi["return_rate"],
		"purchase_return_rate": p_kpi["return_rate"],
		"days_cover": (stock_value / daily_out) if daily_out else None,
		"transfer_value": sum(flt(t.amount) for t in transfers),
		"wh_customers": sum(w["amount"] for w in accounting._withholding_customers(company, from_date, to_date, wh_accounts)),
		"wh_suppliers": sum(w["amount"] for w in accounting._withholding_suppliers(company, from_date, to_date, wh_accounts)),
	}

	return {
		"currency": company_currency(company),
		"company": company,
		"kpis": kpis,
		"ratios": ratios,
		"pulse": _pulse(s_lines, p_lines, pl, from_date, to_date, period),
		"cash_trend": accounting._cash_trend(cash_moves, from_date, to_date, period),
		"attention": _attention(company, kpis, debtors, creditors, reorder, position, slow),
		"top_customers": sales._top_customers(company, s_sales)[:TOP],
		"sales_team": sales.sales_persons(s_sales, s_returns, top=TOP),
		"top_sold": top_sold,
		"top_suppliers": procurement._top_suppliers(p_buys)[:TOP],
		"top_bought": top_bought,
		"branches": stock._by_warehouse(f)[:TOP],
		"receivable_aging": accounting._aging_totals(debtors),
		"payable_aging": accounting._aging_totals(creditors),
		"top_debtors": sorted(debtors, key=lambda d: d["outstanding"], reverse=True)[:TOP],
	}


def _pulse(s_lines, p_lines, pl, from_date, to_date, period):
	"""Net sales, net purchases (both excl. VAT, net of returns) and net profit per bucket."""
	series = ("sales", "purchases", "profit")
	buckets = empty_buckets(from_date, to_date, period, series)
	for r in s_lines:
		b = buckets.get(bucket(r.posting_date, period)[0])
		if b:
			b["sales"] += flt(r.net_amount)
	for r in p_lines:
		b = buckets.get(bucket(r.received_date, period)[0])
		if b:
			b["purchases"] += flt(r.net_amount)
	for r in pl:
		b = buckets.get(bucket(r.posting_date, period)[0])
		if b:
			b["profit"] += flt(r.income) - flt(r.expense)
	return trend_payload(buckets, series)


def _attention(company, k, debtors, creditors, reorder, position, slow):
	"""Plain-language list of things a manager should look at, most serious first."""
	items = []
	today = nowdate()

	def add(level, title, detail, route, amount=None):
		items.append({"level": level, "title": title, "detail": detail, "route": route, "amount": amount})

	very_late = [d for d in debtors if d["d90p"] > 0]
	if very_late:
		add("danger", _("Receivables over 90 days"),
			_("{0} customers owe money that is more than 90 days past due").format(len(very_late)),
			"accounting-dashboard", sum(d["d90p"] for d in very_late))

	over_limit = _customers_over_credit_limit(company, debtors)
	if over_limit:
		add("danger", _("Customers over credit limit"),
			_("{0} customers owe more than their approved credit limit").format(len(over_limit)),
			"accounting-dashboard", sum(o["excess"] for o in over_limit))

	if k["profit"] < 0:
		add("danger", _("Operating at a loss"), _("Expenses exceeded income in the selected period"),
			"accounting-dashboard", k["profit"])
	elif k["profit_prev"] > 0 and k["profit"] < k["profit_prev"] * 0.8:
		add("warning", _("Profit down on previous period"),
			_("Net profit fell {0}% compared with the previous period").format(
				round((1 - k["profit"] / k["profit_prev"]) * 100, 1)),
			"accounting-dashboard")

	if k["sales_prev"] > 0 and k["sales"] < k["sales_prev"] * 0.9:
		add("warning", _("Sales down on previous period"),
			_("Sales fell {0}% compared with the previous period").format(round((1 - k["sales"] / k["sales_prev"]) * 100, 1)),
			"sales-dashboard")

	out_of_stock = [r for r in reorder if flt(r.projected_qty) <= 0]
	if out_of_stock:
		add("danger", _("Items out of stock"),
			_("{0} reorder items have nothing available in their warehouse").format(len(out_of_stock)),
			"stock-dashboard")
	if len(reorder) > len(out_of_stock):
		add("warning", _("Items below reorder level"),
			_("{0} item and warehouse pairs need replenishing").format(len(reorder) - len(out_of_stock)),
			"stock-dashboard")

	negative = [p for p in position if flt(p.actual_qty) < 0]
	if negative:
		add("warning", _("Negative stock"), _("{0} items show a negative balance, which distorts valuation").format(len(negative)),
			"stock-dashboard")

	late_po = frappe.db.sql(
		"""
		SELECT COUNT(DISTINCT po.name), COUNT(*)
		FROM `tabPurchase Order Item` poi
		INNER JOIN `tabPurchase Order` po ON po.name = poi.parent
		WHERE po.docstatus = 1 AND po.company = %(company)s
			AND po.status NOT IN ('Closed', 'Completed', 'On Hold')
			AND poi.qty > poi.received_qty AND poi.schedule_date < %(today)s
		""",
		{"company": company, "today": today},
	)[0]
	if late_po[0]:
		add("warning", _("Supplier deliveries overdue"),
			_("{0} purchase orders have items past their expected date").format(late_po[0]), "procurement-dashboard")

	late_so = frappe.db.sql(
		"""
		SELECT COUNT(DISTINCT so.name), COUNT(*)
		FROM `tabSales Order Item` soi
		INNER JOIN `tabSales Order` so ON so.name = soi.parent
		WHERE so.docstatus = 1 AND so.company = %(company)s
			AND so.status NOT IN ('Closed', 'Completed', 'On Hold')
			AND soi.qty > soi.delivered_qty AND soi.delivery_date < %(today)s
		""",
		{"company": company, "today": today},
	)[0]
	if late_so[0]:
		add("danger", _("Customer deliveries overdue"),
			_("{0} sales orders are past their promised delivery date").format(late_so[0]), "sales-dashboard")

	if k["payable_overdue"] > 0:
		add("info", _("Supplier bills past due"), _("Overdue amounts owed to suppliers"),
			"accounting-dashboard", k["payable_overdue"])

	slow_value = sum(flt(s.stock_value) for s in slow)
	if slow and k["stock_value"] and slow_value / k["stock_value"] > 0.2:
		add("info", _("Slow-moving stock"),
			_("{0} items with no issues in the period hold {1}% of stock value").format(
				len(slow), round(slow_value / k["stock_value"] * 100, 1)),
			"stock-dashboard", slow_value)

	if not items:
		add("good", _("All clear"), _("No overdue receivables, stock-outs or late orders to flag"), None)

	order = {"danger": 0, "warning": 1, "info": 2, "good": 3}
	return sorted(items, key=lambda i: order[i["level"]])


def _customers_over_credit_limit(company, debtors):
	owing = {d["party"]: d["outstanding"] for d in debtors if d["outstanding"] > 0}
	if not owing:
		return []
	limits = frappe.db.sql(
		"""
		SELECT parent, credit_limit FROM `tabCustomer Credit Limit`
		WHERE parenttype = 'Customer' AND company = %(company)s AND credit_limit > 0 AND parent IN %(customers)s
		""",
		{"company": company, "customers": tuple(owing)},
	)
	return [
		{"customer": c, "excess": owing[c] - flt(limit)}
		for c, limit in limits
		if owing[c] > flt(limit)
	]
