# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Data source for the Sales Dashboard page.
#
# Everything is aggregated in SQL:
#   - invoice-level figures read Sales Invoice headers only (no line scan) unless an
#     Item Group filter is set;
#   - every item-level figure (top items by value and qty, returns, item groups,
#     item and line counts) comes from ONE grouped scan of invoice lines.
# A line's amount incl. VAT is its net amount grossed up by the invoice's
# tax-to-net ratio, so line totals reconcile to invoice grand totals.

import frappe
from frappe.utils import add_days, flt, nowdate

from aqiq_dashboards.api.utils import (
	TOP_N,
	cached,
	check_access,
	company_currency,
	daily_series,
	fold_trend,
	parse_range,
	previous_range,
	rollup_items,
	split_other,
	tree_values,
	trend_grain,
	trend_scope,
)

LINE_GROSS = "sii.base_net_amount * (1 + IFNULL(si.base_total_taxes_and_charges / NULLIF(si.base_net_total, 0), 0))"
REGISTER_PREVIEW = 15
# line cost center, falling back to the invoice's own cost center
COST_CENTER = "COALESCE(NULLIF(sii.cost_center, ''), si.cost_center)"


@frappe.whitelist()
def get_dashboard_data(company, from_date, to_date, period="Monthly", customer=None, item_group=None, refresh=0, **kwargs):
	v = check_access("Sales Invoice", company, dashboard="sales", customer=("Customer", customer), item_group=("Item Group", item_group))
	from_date, to_date, period = parse_range(from_date, to_date, period)
	f = frappe._dict(company=company, from_date=from_date, to_date=to_date, customer=v.customer, item_group=v.item_group)
	return cached("sales", dict(f, period=period), lambda: build(f, period), refresh)


def build(f, period):
	prev_from, prev_to = previous_range(f.from_date, f.to_date, period)
	prev = frappe._dict(f, from_date=prev_from, to_date=prev_to)
	tf = trend_scope(f, period)

	items = item_rollup(f)
	k = kpis(f, prev, items)
	return {
		"currency": company_currency(f.company),
		"kpis": k,
		"trend": fold_trend(by_date(tf), "posting_date", {"sales": "sales", "returns": "returns", "invoices": "invoices"},
			tf.from_date, tf.to_date, trend_grain(period, tf.from_date, tf.to_date)),
		# the heatmap always shows the last 12 months, whatever period is selected
		"calendar": daily_series(by_date(frappe._dict(f, from_date=add_days(f.to_date, -364))), "posting_date", "sales"),
		"top_items_value": items["top_value"],
		"top_items_qty": items["top_qty"],
		"top_returned": items["returned"],
		"top_customers": top_customers(f, k["total"]),
		"sales_persons": sales_persons(f, k["total"]),
		"cost_centers": split_other(grouped(f, COST_CENTER, lines=True), keep=7),
		"item_groups": split_other(items["groups"]),
		"pipeline": quotation_pipeline(f),
		"open_orders": open_orders(f),
		"register": register_preview(f, items["lines"]),
	}


def quotation_pipeline(f):
	"""Quotations raised in the period and what became of them."""
	values = dict(f)
	cond = ["q.docstatus = 1", "q.company = %(company)s", "q.transaction_date BETWEEN %(from_date)s AND %(to_date)s"]
	if f.customer:
		cond.append("q.quotation_to = 'Customer' AND q.party_name = %(customer)s")
	row = frappe.db.sql(
		f"""
		SELECT
			COUNT(*) AS quoted_count,
			SUM(q.base_grand_total) AS quoted,
			SUM(CASE WHEN q.status IN ('Ordered', 'Partially Ordered') THEN q.base_grand_total ELSE 0 END) AS won,
			SUM(CASE WHEN q.status IN ('Ordered', 'Partially Ordered') THEN 1 ELSE 0 END) AS won_count,
			SUM(CASE WHEN q.status = 'Lost' THEN q.base_grand_total ELSE 0 END) AS lost,
			SUM(CASE WHEN q.status = 'Lost' THEN 1 ELSE 0 END) AS lost_count,
			SUM(CASE WHEN q.status = 'Expired' THEN q.base_grand_total ELSE 0 END) AS expired,
			SUM(CASE WHEN q.status = 'Expired' THEN 1 ELSE 0 END) AS expired_count,
			SUM(CASE WHEN q.status IN ('Open', 'Replied') THEN q.base_grand_total ELSE 0 END) AS open,
			SUM(CASE WHEN q.status IN ('Open', 'Replied') THEN 1 ELSE 0 END) AS open_count
		FROM `tabQuotation` q
		WHERE {" AND ".join(cond)}
		""",
		values,
		as_dict=True,
	)[0]
	decided = flt(row.won) + flt(row.lost) + flt(row.expired)
	row.conversion = (flt(row.won) / decided * 100) if decided else None
	return row


# ---------- scope ----------


def scope(f, lines=None):
	"""FROM, WHERE, values and the gross / net expressions for invoice-level or line-level reads."""
	lines = lines or bool(f.item_group)
	values = dict(f)
	where = [
		"si.docstatus = 1",
		"si.company = %(company)s",
		"si.posting_date BETWEEN %(from_date)s AND %(to_date)s",
	]
	if f.customer:
		where.append("si.customer = %(customer)s")

	if lines:
		source = "`tabSales Invoice Item` sii INNER JOIN `tabSales Invoice` si ON si.name = sii.parent"
		if f.item_group:
			where.append("sii.item_group IN %(item_groups)s")
			values["item_groups"] = tree_values("Item Group", f.item_group)
		return source, " AND ".join(where), values, LINE_GROSS, "sii.base_net_amount"

	return "`tabSales Invoice` si", " AND ".join(where), values, "si.base_grand_total", "si.base_net_total"


# ---------- figures ----------


def totals(f):
	source, where, values, gross, net = scope(f)
	return frappe.db.sql(
		f"""
		SELECT
			SUM(CASE WHEN si.is_return = 0 THEN {gross} ELSE 0 END) AS sales,
			-SUM(CASE WHEN si.is_return = 1 THEN {gross} ELSE 0 END) AS returns,
			SUM({net}) AS net_sales,
			SUM(CASE WHEN si.is_return = 0 THEN {gross} - {net} ELSE 0 END) AS vat,
			COUNT(DISTINCT CASE WHEN si.is_return = 0 THEN si.name END) AS invoices,
			COUNT(DISTINCT CASE WHEN si.is_return = 0 THEN si.customer END) AS customers
		FROM {source}
		WHERE {where}
		""",
		values,
		as_dict=True,
	)[0]


def kpis(f, prev, items):
	now, before = totals(f), totals(prev)
	sales, invoices = flt(now.sales), now.invoices or 0
	net_sales = flt(now.net_sales)
	cogs = cost_of_sales(f)
	gross_profit = net_sales - cogs

	new_customers = frappe.db.sql(
		f"""
		SELECT COUNT(DISTINCT si.customer)
		FROM `tabSales Invoice` si
		WHERE si.docstatus = 1 AND si.is_return = 0 AND si.company = %(company)s
			AND si.posting_date BETWEEN %(from_date)s AND %(to_date)s
			{"AND si.customer = %(customer)s" if f.customer else ""}
			AND NOT EXISTS (
				SELECT 1 FROM `tabSales Invoice` p
				WHERE p.customer = si.customer AND p.company = si.company
					AND p.docstatus = 1 AND p.is_return = 0 AND p.posting_date < %(from_date)s
			)
		""",
		dict(f),
	)[0][0]

	# net of credit notes, matching the Accounting dashboard
	receivable = frappe.db.sql(
		f"""
		SELECT SUM(outstanding_amount) AS amount,
			SUM(CASE WHEN outstanding_amount > 0 AND due_date < %(today)s THEN outstanding_amount ELSE 0 END) AS overdue
		FROM `tabSales Invoice`
		WHERE docstatus = 1 AND company = %(company)s AND outstanding_amount != 0
			{"AND customer = %(customer)s" if f.customer else ""}
		""",
		{"company": f.company, "customer": f.customer, "today": nowdate()},
		as_dict=True,
	)[0]

	return {
		"total": sales,
		"total_prev": flt(before.sales),
		"vat": flt(now.vat),
		"net_sales": net_sales,
		"cogs": cogs,
		"gross_profit": gross_profit,
		"gross_margin": (gross_profit / net_sales * 100) if net_sales else 0,
		"invoices": invoices,
		"invoices_prev": before.invoices or 0,
		"customers": now.customers or 0,
		"new_customers": new_customers or 0,
		"items": items["count"],
		"avg_invoice": sales / invoices if invoices else 0,
		"returns": flt(now.returns),
		"return_rate": (flt(now.returns) / sales * 100) if sales else 0,
		"receivable": flt(receivable.amount),
		"receivable_overdue": flt(receivable.overdue),
	}


def by_date(f):
	source, where, values, gross, _net = scope(f)
	return frappe.db.sql(
		f"""
		SELECT
			si.posting_date,
			SUM(CASE WHEN si.is_return = 0 THEN {gross} ELSE 0 END) AS sales,
			-SUM(CASE WHEN si.is_return = 1 THEN {gross} ELSE 0 END) AS returns,
			COUNT(DISTINCT CASE WHEN si.is_return = 0 THEN si.name END) AS invoices
		FROM {source}
		WHERE {where}
		GROUP BY si.posting_date
		""",
		values,
		as_dict=True,
	)


def item_rollup(f, top=TOP_N):
	"""One grouped scan of invoice lines -> top items by value and qty, returned items,
	item-group totals, distinct item count and line count."""
	source, where, values, gross, _net = scope(f, lines=True)
	rows = frappe.db.sql(
		f"""
		SELECT
			sii.item_code,
			sii.item_group,
			si.is_return,
			MAX(sii.item_name) AS item_name,
			MAX(sii.stock_uom) AS uom,
			SUM(sii.stock_qty) AS qty,
			SUM({gross}) AS amount,
			COUNT(DISTINCT si.name) AS docs,
			COUNT(*) AS line_count
		FROM {source}
		WHERE {where}
		GROUP BY sii.item_code, sii.item_group, si.is_return
		""",
		values,
		as_dict=True,
	)
	return rollup_items(rows, top)


def grouped(f, field, lines=False):
	source, where, values, gross, _net = scope(f, lines=lines)
	return frappe.db.sql(
		f"""
		SELECT {field} AS label, SUM({gross}) AS value
		FROM {source}
		WHERE {where} AND si.is_return = 0
		GROUP BY {field}
		""",
		values,
		as_dict=True,
	)


def top_customers(f, total, top=TOP_N):
	source, where, values, gross, _net = scope(f)
	rows = frappe.db.sql(
		f"""
		SELECT
			si.customer,
			MAX(si.customer_name) AS customer_name,
			SUM({gross}) AS amount,
			COUNT(DISTINCT si.name) AS invoices
		FROM {source}
		WHERE {where} AND si.is_return = 0
		GROUP BY si.customer
		ORDER BY amount DESC
		LIMIT {int(top)}
		""",
		values,
		as_dict=True,
	)
	if not rows:
		return rows

	total = flt(total) or 1
	owed = dict(
		frappe.db.sql(
			"""
			SELECT customer, SUM(outstanding_amount) FROM `tabSales Invoice`
			WHERE docstatus = 1 AND company = %(company)s AND customer IN %(customers)s
			GROUP BY customer
			""",
			{"company": f.company, "customers": tuple(r.customer for r in rows)},
		)
	)
	for r in rows:
		r.share = flt(r.amount) / total * 100
		r.outstanding = flt(owed.get(r.customer))
	return rows


def sales_persons(f, total, top=TOP_N):
	"""Rank the users who raised the invoices (Sales Invoice owner)."""
	source, where, values, gross, _net = scope(f)
	rows = frappe.db.sql(
		f"""
		SELECT
			si.owner AS user,
			SUM(CASE WHEN si.is_return = 0 THEN {gross} ELSE 0 END) AS amount,
			-SUM(CASE WHEN si.is_return = 1 THEN {gross} ELSE 0 END) AS returns,
			COUNT(DISTINCT CASE WHEN si.is_return = 0 THEN si.name END) AS invoices,
			COUNT(DISTINCT CASE WHEN si.is_return = 0 THEN si.customer END) AS customers
		FROM {source}
		WHERE {where}
		GROUP BY si.owner
		HAVING amount > 0
		ORDER BY amount DESC
		LIMIT {int(top)}
		""",
		values,
		as_dict=True,
	)
	if not rows:
		return rows

	total = flt(total) or 1
	users = {
		u.name: u
		for u in frappe.get_all("User", filters={"name": ["in", [r.user for r in rows]]}, fields=["name", "full_name", "email"])
	}
	for r in rows:
		u = users.get(r.user) or {}
		r.full_name = u.get("full_name") or r.user
		r.email = u.get("email") or r.user
		r.share = flt(r.amount) / total * 100
		r.avg_invoice = flt(r.amount) / r.invoices if r.invoices else 0
	return rows


def cost_of_sales(f):
	"""Valuation of stock that left on sales documents in the period, net of customer returns.
	Service / non-stock items carry no cost here, so their margin counts in full."""
	conditions = [
		"sle.is_cancelled = 0",
		"sle.company = %(company)s",
		"sle.posting_date BETWEEN %(from_date)s AND %(to_date)s",
		"sle.voucher_type IN ('Delivery Note', 'Sales Invoice')",
	]
	values = dict(f)
	joins = ""
	if f.customer:
		joins += """
			LEFT JOIN `tabDelivery Note` dn ON dn.name = sle.voucher_no AND sle.voucher_type = 'Delivery Note'
			LEFT JOIN `tabSales Invoice` si ON si.name = sle.voucher_no AND sle.voucher_type = 'Sales Invoice'"""
		conditions.append("COALESCE(dn.customer, si.customer) = %(customer)s")
	if f.item_group:
		joins += " INNER JOIN `tabItem` i ON i.name = sle.item_code"
		conditions.append("i.item_group IN %(item_groups)s")
		values["item_groups"] = tree_values("Item Group", f.item_group)

	return -flt(
		frappe.db.sql(
			f"""
			SELECT SUM(sle.stock_value_difference)
			FROM `tabStock Ledger Entry` sle {joins}
			WHERE {" AND ".join(conditions)}
			""",
			values,
		)[0][0]
	)


def open_orders(f, top=TOP_N):
	"""Items on submitted, open Sales Orders still awaiting delivery (not date bound)."""
	conditions = [
		"so.docstatus = 1",
		"so.company = %(company)s",
		"so.status NOT IN ('Closed', 'Completed', 'On Hold')",
		"soi.qty > soi.delivered_qty",
	]
	values = {"company": f.company, "today": nowdate()}
	if f.customer:
		conditions.append("so.customer = %(customer)s")
		values["customer"] = f.customer
	if f.item_group:
		conditions.append("soi.item_group IN %(item_groups)s")
		values["item_groups"] = tree_values("Item Group", f.item_group)

	return frappe.db.sql(
		f"""
		SELECT
			soi.item_code,
			MAX(soi.item_name) AS item_name,
			MAX(soi.stock_uom) AS uom,
			COUNT(DISTINCT so.name) AS orders,
			COUNT(DISTINCT so.customer) AS customers,
			SUM(soi.stock_qty) AS ordered_qty,
			SUM(soi.delivered_qty * soi.conversion_factor) AS delivered_qty,
			SUM((soi.qty - soi.delivered_qty) * soi.conversion_factor) AS pending_qty,
			SUM((soi.qty - soi.delivered_qty) * soi.base_net_rate) AS pending_value,
			MIN(soi.delivery_date) AS next_due,
			SUM(CASE WHEN soi.delivery_date < %(today)s THEN 1 ELSE 0 END) AS overdue_lines
		FROM `tabSales Order Item` soi
		INNER JOIN `tabSales Order` so ON so.name = soi.parent
		WHERE {" AND ".join(conditions)}
		GROUP BY soi.item_code
		ORDER BY pending_value DESC
		LIMIT {int(top)}
		""",
		values,
		as_dict=True,
	)


def register_preview(f, total_lines):
	"""Latest lines. Picks the latest invoices from the header index first, then reads only their lines."""
	source, where, values, gross, _net = scope(f, lines=True)
	if f.item_group:
		# lines must match the group, so the header shortcut can't be used
		recent = ""
	else:
		names = frappe.db.sql_list(
			f"""
			SELECT si.name FROM `tabSales Invoice` si
			WHERE {scope(f, lines=False)[1]}
			ORDER BY si.posting_date DESC, si.creation DESC, si.name DESC
			LIMIT {REGISTER_PREVIEW}
			""",
			values,
		)
		if not names:
			return {"rows": [], "total_rows": 0}
		values["recent"] = tuple(names)
		recent = "AND si.name IN %(recent)s"

	rows = frappe.db.sql(
		f"""
		SELECT si.posting_date, si.name AS invoice, si.customer, si.customer_name, si.is_return,
			sii.item_code, sii.item_name, sii.qty, sii.uom, {gross} AS gross_amount
		FROM {source}
		WHERE {where} {recent}
		ORDER BY si.posting_date DESC, si.creation DESC, si.name DESC, sii.idx
		LIMIT {REGISTER_PREVIEW}
		""",
		values,
		as_dict=True,
	)
	return {"rows": rows, "total_rows": total_lines}
