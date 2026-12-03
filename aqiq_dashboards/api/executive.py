# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Data source for the Executive Dashboard page (CEOs, directors, managers).
#
# Every figure comes from the same aggregated SQL functions the Sales,
# Procurement, Stock and Accounting dashboards use, so the executive view
# always agrees with the module views it links to. The payload is cached.

import frappe
from frappe import _
from frappe.utils import add_days, flt, nowdate

from aqiq_dashboards.api import accounting, procurement, sales, stock
from aqiq_dashboards.api.utils import (
	allowed_values,
	cached,
	check_unrestricted,
	company_currency,
	fold_trend,
	parse_range,
	previous_range,
	trend_grain,
	trend_scope,
)

TOP = 5
EXECUTIVE_ROLES = ("System Manager", "Accounts Manager", "Sales Manager", "Purchase Manager", "Stock Manager")


@frappe.whitelist()
def get_dashboard_data(company, from_date, to_date, period="Monthly", refresh=0, **kwargs):
	# a cross-module view: limited to manager roles rather than per-doctype read access
	frappe.only_for(EXECUTIVE_ROLES)
	if not company:
		frappe.throw(_("Company is required"))
	companies = allowed_values("Company", "GL Entry")
	if companies and company not in companies:
		frappe.throw(_("Not permitted to view data for company {0}").format(company), frappe.PermissionError)
	# a whole-company view: lists every debtor, creditor and warehouse
	check_unrestricted(("Customer", "Sales Invoice"), ("Supplier", "Purchase Invoice"), ("Warehouse", "Stock Ledger Entry"))
	from_date, to_date, period = parse_range(from_date, to_date, period)
	f = frappe._dict(company=company, from_date=from_date, to_date=to_date,
		customer=None, supplier=None, item_group=None, warehouse=None)
	return cached("executive", dict(f, period=period), lambda: build(f, period), refresh)


def build(f, period):
	company, from_date, to_date = f.company, f.from_date, f.to_date
	prev_from, prev_to = previous_range(from_date, to_date, period)
	prev = frappe._dict(f, from_date=prev_from, to_date=prev_to)
	tf = trend_scope(f, period)
	grain = trend_grain(period, tf.from_date, tf.to_date)

	# sales
	s_items = sales.item_rollup(f, top=TOP)
	s_k = sales.kpis(f, prev, s_items)
	s_daily = sales.by_date(tf)

	# procurement
	p_items = procurement.item_rollup(f, top=TOP)
	p_k = procurement.kpis(f, prev)
	p_daily = procurement.by_date(tf)

	# stock
	pos = stock.position(f)
	cover_out = flt(stock.movement_totals(frappe._dict(f, from_date=add_days(to_date, -89))).out_value)
	reorder = stock.reorder_alerts(f, top=1)
	slow = stock.slow_movers(f, top=1)
	daily_out = cover_out / 90

	# accounting
	pl = accounting.pl_by_date(company, from_date, to_date)
	prev_pl = accounting.pl_totals(company, prev_from, prev_to)
	cash_moves = accounting.cash_by_date(company, from_date, to_date)
	trend_pl = pl if tf is f else accounting.pl_by_date(company, tf.from_date, tf.to_date)
	trend_cash = cash_moves if tf is f else accounting.cash_by_date(company, tf.from_date, tf.to_date)
	vat = accounting.vat_position(company, from_date, to_date)
	debtors = accounting.open_by_party(company, "Customer", "Receivable", to_date)
	creditors = accounting.open_by_party(company, "Supplier", "Payable", to_date)

	income = sum(flt(r.income) for r in pl)
	expense = sum(flt(r.expense) for r in pl)
	prev_profit = flt(prev_pl.income) - flt(prev_pl.expense)
	receivable = sum(flt(d.outstanding) for d in debtors)
	receivable_overdue = sum(flt(d.overdue) for d in debtors)
	payable = sum(flt(c.outstanding) for c in creditors)
	collected = sum(flt(r.received) for r in cash_moves)

	k = {
		"sales": s_k["total"],
		"sales_prev": s_k["total_prev"],
		"gross_profit": s_k["gross_profit"],
		"gross_margin": s_k["gross_margin"],
		"income": income,
		"expense": expense,
		"expense_prev": flt(prev_pl.expense),
		"profit": income - expense,
		"profit_prev": prev_profit,
		"net_margin": ((income - expense) / income * 100) if income else 0,
		"cash": accounting.cash_balance(company, to_date),
		"cash_currencies": accounting.cash_by_currency(accounting.cash_by_account(company, to_date), company),
		"receivable": receivable,
		"receivable_overdue": receivable_overdue,
		"payable": payable,
		"payable_overdue": sum(flt(c.overdue) for c in creditors),
		"collected": collected,
		"collected_prev": accounting.collected_total(company, prev_from, prev_to),
		"purchases": p_k["total"],
		"purchases_prev": p_k["total_prev"],
		"stock_value": flt(pos.stock_value),
		"skus": pos.skus or 0,
		"negative": pos.negative or 0,
		"invoices": s_k["invoices"],
		"customers": s_k["customers"],
		"sales_return_rate": s_k["return_rate"],
		"days_cover": (flt(pos.stock_value) / daily_out) if daily_out else None,
		"below_reorder": reorder["count"],
		"out_of_stock": reorder["out_of_stock"],
		"slow_value": slow["value"],
		"slow_count": slow["count"],
		"vat_net": vat["net"],
	}

	pulse_rows = [frappe._dict(d=r.posting_date, s=r.sales, p=0, n=0) for r in s_daily]
	pulse_rows += [frappe._dict(d=r.received_date, s=0, p=r.purchases, n=0) for r in p_daily]
	pulse_rows += [frappe._dict(d=r.posting_date, s=0, p=0, n=r.profit) for r in trend_pl]

	return {
		"currency": company_currency(company),
		"company": company,
		"kpis": k,
		"ratios": accounting.ratios(company, from_date, to_date, receivable, payable, collected, receivable_overdue),
		"pulse": fold_trend(pulse_rows, "d", {"sales": "s", "purchases": "p", "profit": "n"}, tf.from_date, tf.to_date, grain),
		"cash_trend": fold_trend(trend_cash, "posting_date", {"received": "received", "paid": "paid"},
			tf.from_date, tf.to_date, grain),
		"attention": attention(f, k, debtors),
		"top_customers": sales.top_customers(f, s_k["total"], top=TOP),
		"sales_team": sales.sales_persons(f, s_k["total"], top=TOP),
		"top_sold": s_items["top_value"],
		"top_suppliers": procurement.top_suppliers(f, p_k["total"], top=TOP),
		"top_bought": p_items["top_value"],
		"branches": stock.by_warehouse(f, top=TOP),
		"receivable_aging": accounting.aging_totals(debtors),
		"payable_aging": accounting.aging_totals(creditors),
		"top_debtors": accounting.top_parties(debtors, "Customer", top=TOP),
	}


def attention(f, k, debtors):
	"""Plain-language list of things a manager should look at, most serious first."""
	items = []
	today = nowdate()

	def add(level, title, detail, route, amount=None):
		items.append({"level": level, "title": title, "detail": detail, "route": route, "amount": amount})

	very_late = [d for d in debtors if flt(d.d90p) > 0]
	if very_late:
		add("danger", _("Receivables over 90 days"),
			_("{0} customers owe money more than 90 days past due").format(len(very_late)),
			"accounting-dashboard", sum(flt(d.d90p) for d in very_late))

	over_limit = accounting.customers_over_limit(f.company, debtors)
	if over_limit:
		add("danger", _("Customers over credit limit"),
			_("{0} customers owe more than their approved credit limit").format(len(over_limit)),
			"accounting-dashboard", sum(o["excess"] for o in over_limit))

	if k["profit"] < 0:
		add("danger", _("Operating at a loss"), _("Expenses exceeded income in the selected period"),
			"accounting-dashboard", k["profit"])
	elif k["profit_prev"] > 0 and k["profit"] < k["profit_prev"] * 0.8:
		add("warning", _("Profit down on previous period"),
			_("Net profit fell {0}% against the previous period").format(round((1 - k["profit"] / k["profit_prev"]) * 100, 1)),
			"accounting-dashboard")

	if k["sales_prev"] > 0 and k["sales"] < k["sales_prev"] * 0.9:
		add("warning", _("Sales down on previous period"),
			_("Sales fell {0}% against the previous period").format(round((1 - k["sales"] / k["sales_prev"]) * 100, 1)),
			"sales-dashboard")

	if k["out_of_stock"]:
		add("danger", _("Items out of stock"),
			_("{0} reorder items have nothing available in their warehouse").format(k["out_of_stock"]), "stock-dashboard")
	if k["below_reorder"] > k["out_of_stock"]:
		add("warning", _("Items below reorder level"),
			_("{0} item and warehouse pairs need replenishing").format(k["below_reorder"] - k["out_of_stock"]),
			"stock-dashboard")
	if k["negative"]:
		add("warning", _("Negative stock"),
			_("{0} items show a negative balance, which distorts valuation").format(k["negative"]), "stock-dashboard")

	late = frappe.db.sql(
		"""
		SELECT
			(SELECT COUNT(DISTINCT po.name) FROM `tabPurchase Order Item` poi
				INNER JOIN `tabPurchase Order` po ON po.name = poi.parent
				WHERE po.docstatus = 1 AND po.company = %(company)s
					AND po.status NOT IN ('Closed', 'Completed', 'On Hold')
					AND poi.qty > poi.received_qty AND poi.schedule_date < %(today)s) AS po,
			(SELECT COUNT(DISTINCT so.name) FROM `tabSales Order Item` soi
				INNER JOIN `tabSales Order` so ON so.name = soi.parent
				WHERE so.docstatus = 1 AND so.company = %(company)s
					AND so.status NOT IN ('Closed', 'Completed', 'On Hold')
					AND soi.qty > soi.delivered_qty AND soi.delivery_date < %(today)s) AS so
		""",
		{"company": f.company, "today": today},
		as_dict=True,
	)[0]
	if late.so:
		add("danger", _("Customer deliveries overdue"),
			_("{0} sales orders are past their promised delivery date").format(late.so), "sales-dashboard")
	if late.po:
		add("warning", _("Supplier deliveries overdue"),
			_("{0} purchase orders have items past their expected date").format(late.po), "procurement-dashboard")

	if k["payable_overdue"] > 0:
		add("info", _("Supplier bills past due"), _("Overdue amounts owed to suppliers"),
			"accounting-dashboard", k["payable_overdue"])

	if k["slow_count"] and k["stock_value"] and k["slow_value"] / k["stock_value"] > 0.2:
		add("info", _("Slow-moving stock"),
			_("{0} items with no issues in the period hold {1}% of stock value").format(
				k["slow_count"], round(k["slow_value"] / k["stock_value"] * 100, 1)),
			"stock-dashboard", k["slow_value"])

	if not items:
		add("good", _("All clear"), _("No overdue receivables, stock-outs or late orders to flag"), None)

	order = {"danger": 0, "warning": 1, "info": 2, "good": 3}
	return sorted(items, key=lambda i: order[i["level"]])
