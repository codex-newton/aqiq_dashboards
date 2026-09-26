# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Data source for the Sales Dashboard page.
# One line per submitted Sales Invoice item. VAT per line is the invoice's
# total taxes apportioned by the line's share of the invoice net total, so
# "incl. VAT" figures reconcile to invoice grand totals (before rounding).

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from aqiq_dashboards.api.utils import (
	TOP_N,
	bucket,
	check_access,
	company_currency,
	empty_buckets,
	parse_range,
	previous_range,
	rank_items,
	split_other,
	trend_payload,
	tree_values,
)

REGISTER_PREVIEW = 50


@frappe.whitelist()
def get_dashboard_data(company, from_date, to_date, period="Monthly", customer=None, item_group=None, **kwargs):
	check_access("Sales Invoice")
	from_date, to_date, period = parse_range(from_date, to_date, period)

	f = frappe._dict(company=company, from_date=from_date, to_date=to_date, customer=customer, item_group=item_group)
	lines = get_sales_lines(f)
	sales = [r for r in lines if not r.is_return]
	returns = [r for r in lines if r.is_return]

	prev_from, prev_to = previous_range(from_date, to_date)
	prev_sales = [r for r in get_sales_lines(frappe._dict(f, from_date=prev_from, to_date=prev_to)) if not r.is_return]

	top_value, top_qty = rank_items(sales)
	top_returned, _unused = rank_items(returns, absolute=True)

	return {
		"currency": company_currency(company),
		"kpis": _kpis(f, sales, returns, prev_sales),
		"trend": _trend(sales, returns, from_date, to_date, period),
		"top_items_value": top_value,
		"top_items_qty": top_qty,
		"top_returned": top_returned,
		"top_customers": _top_customers(company, sales),
		"sales_persons": sales_persons(sales, returns),
		"territories": _ranked_by(sales, "territory"),
		"item_groups": split_other(_sum_by(sales, "item_group").items()),
		"open_orders": _open_orders(f),
		"register": _register_preview(lines),
	}


def get_sales_lines(f):
	conditions = [
		"si.docstatus = 1",
		"si.company = %(company)s",
		"si.posting_date BETWEEN %(from_date)s AND %(to_date)s",
	]
	values = dict(f)
	if f.customer:
		conditions.append("si.customer = %(customer)s")
	if f.item_group:
		conditions.append("sii.item_group IN %(item_groups)s")
		values["item_groups"] = tree_values("Item Group", f.item_group)

	rows = frappe.db.sql(
		f"""
		SELECT
			si.posting_date,
			si.name AS invoice,
			si.customer,
			si.customer_name,
			si.territory,
			si.owner,
			si.is_return,
			si.base_net_total,
			si.base_total_taxes_and_charges,
			sii.item_code,
			sii.item_name,
			sii.item_group,
			sii.qty,
			sii.uom,
			sii.stock_qty,
			sii.stock_uom,
			sii.base_net_amount AS net_amount
		FROM `tabSales Invoice Item` sii
		INNER JOIN `tabSales Invoice` si ON si.name = sii.parent
		WHERE {" AND ".join(conditions)}
		ORDER BY si.posting_date, si.name, sii.idx
		""",
		values,
		as_dict=True,
	)

	for r in rows:
		share = flt(r.net_amount) / flt(r.base_net_total) if flt(r.base_net_total) else 0
		r.vat_amount = flt(flt(r.base_total_taxes_and_charges) * share, 2)
		r.gross_amount = flt(r.net_amount) + r.vat_amount
		r.pop("base_net_total", None)
		r.pop("base_total_taxes_and_charges", None)
	return rows


def _sum_by(rows, field):
	out = {}
	for r in rows:
		k = r.get(field) or _("Uncategorised")
		out[k] = out.get(k, 0) + flt(r.gross_amount)
	return out


def _kpis(f, sales, returns, prev_sales):
	total = sum(flt(r.gross_amount) for r in sales)
	returned = abs(sum(flt(r.gross_amount) for r in returns))
	invoices = len({r.invoice for r in sales})
	customers = {r.customer for r in sales}

	new_customers = 0
	if customers:
		new_customers = frappe.db.sql(
			"""
			SELECT COUNT(*) FROM (
				SELECT customer, MIN(posting_date) AS first_date
				FROM `tabSales Invoice`
				WHERE docstatus = 1 AND is_return = 0 AND company = %(company)s AND customer IN %(customers)s
				GROUP BY customer
			) t
			WHERE t.first_date BETWEEN %(from_date)s AND %(to_date)s
			""",
			{"company": f.company, "customers": tuple(customers), "from_date": f.from_date, "to_date": f.to_date},
		)[0][0]

	receivable = frappe.db.sql(
		f"""
		SELECT SUM(outstanding_amount) AS amount, COUNT(name) AS count,
			SUM(CASE WHEN due_date < %(today)s THEN outstanding_amount ELSE 0 END) AS overdue
		FROM `tabSales Invoice`
		WHERE docstatus = 1 AND company = %(company)s AND outstanding_amount > 0
			{"AND customer = %(customer)s" if f.customer else ""}
		""",
		{"company": f.company, "customer": f.customer, "today": nowdate()},
		as_dict=True,
	)[0]

	net_sales = sum(flt(r.net_amount) for r in sales) + sum(flt(r.net_amount) for r in returns)
	cogs = cost_of_sales(f)
	gross_profit = net_sales - cogs

	return {
		"total": total,
		"total_prev": sum(flt(r.gross_amount) for r in prev_sales),
		"net": sum(flt(r.net_amount) for r in sales),
		"net_sales": net_sales,
		"cogs": cogs,
		"gross_profit": gross_profit,
		"gross_margin": (gross_profit / net_sales * 100) if net_sales else 0,
		"vat": sum(flt(r.vat_amount) for r in sales),
		"invoices": invoices,
		"invoices_prev": len({r.invoice for r in prev_sales}),
		"customers": len(customers),
		"new_customers": new_customers,
		"items": len({r.item_code for r in sales}),
		"avg_invoice": total / invoices if invoices else 0,
		"returns": returned,
		"return_rate": (returned / total * 100) if total else 0,
		"receivable": flt(receivable.amount),
		"receivable_overdue": flt(receivable.overdue),
		"receivable_count": receivable.count or 0,
	}


def cost_of_sales(f):
	"""Valuation of stock that left on sales documents in the period, net of customer returns.
	Service / non-stock items carry no cost here, so their margin is counted in full."""
	conditions = [
		"sle.is_cancelled = 0",
		"sle.company = %(company)s",
		"sle.posting_date BETWEEN %(from_date)s AND %(to_date)s",
		"sle.voucher_type IN ('Delivery Note', 'Sales Invoice')",
	]
	values = dict(f)
	if f.customer:
		conditions.append("COALESCE(dn.customer, si.customer) = %(customer)s")
	if f.item_group:
		conditions.append("i.item_group IN %(item_groups)s")
		values["item_groups"] = tree_values("Item Group", f.item_group)

	return -flt(
		frappe.db.sql(
			f"""
			SELECT SUM(sle.stock_value_difference)
			FROM `tabStock Ledger Entry` sle
			INNER JOIN `tabItem` i ON i.name = sle.item_code
			LEFT JOIN `tabDelivery Note` dn ON dn.name = sle.voucher_no AND sle.voucher_type = 'Delivery Note'
			LEFT JOIN `tabSales Invoice` si ON si.name = sle.voucher_no AND sle.voucher_type = 'Sales Invoice'
			WHERE {" AND ".join(conditions)}
			""",
			values,
		)[0][0]
	)


def sales_persons(sales, returns, top=TOP_N):
	"""Rank the users who raised the invoices (Sales Invoice owner) by sales incl. VAT."""
	total = sum(flt(r.gross_amount) for r in sales) or 1
	agg = {}
	for r in sales:
		a = agg.setdefault(r.owner, {"user": r.owner, "amount": 0, "returns": 0, "invoices": set(), "customers": set()})
		a["amount"] += flt(r.gross_amount)
		a["invoices"].add(r.invoice)
		a["customers"].add(r.customer)
	for r in returns:
		if r.owner in agg:
			agg[r.owner]["returns"] += abs(flt(r.gross_amount))

	top_rows = sorted(agg.values(), key=lambda a: a["amount"], reverse=True)[:top]
	users = {
		u.name: u
		for u in frappe.get_all(
			"User", filters={"name": ["in", [a["user"] for a in top_rows]]}, fields=["name", "full_name", "email"]
		)
	} if top_rows else {}

	return [
		{
			"user": a["user"],
			"full_name": (users.get(a["user"]) or {}).get("full_name") or a["user"],
			"email": (users.get(a["user"]) or {}).get("email") or a["user"],
			"amount": a["amount"],
			"returns": a["returns"],
			"invoices": len(a["invoices"]),
			"customers": len(a["customers"]),
			"avg_invoice": a["amount"] / len(a["invoices"]) if a["invoices"] else 0,
			"share": a["amount"] / total * 100,
		}
		for a in top_rows
	]


def _trend(sales, returns, from_date, to_date, period):
	series = ("sales", "returns")
	buckets = empty_buckets(from_date, to_date, period, series)
	for r in sales:
		b = buckets.get(bucket(r.posting_date, period)[0])
		if b:
			b["sales"] += flt(r.gross_amount)
	for r in returns:
		b = buckets.get(bucket(r.posting_date, period)[0])
		if b:
			b["returns"] += abs(flt(r.gross_amount))
	return trend_payload(buckets, series)


def _top_customers(company, sales):
	total = sum(flt(r.gross_amount) for r in sales) or 1
	agg = {}
	for r in sales:
		a = agg.setdefault(
			r.customer,
			{"customer": r.customer, "customer_name": r.customer_name, "amount": 0, "invoices": set(), "items": set()},
		)
		a["amount"] += flt(r.gross_amount)
		a["invoices"].add(r.invoice)
		a["items"].add(r.item_code)

	top = sorted(agg.values(), key=lambda a: a["amount"], reverse=True)[:TOP_N]
	outstanding = {}
	if top:
		outstanding = dict(
			frappe.db.sql(
				"""
				SELECT customer, SUM(outstanding_amount)
				FROM `tabSales Invoice`
				WHERE docstatus = 1 AND company = %(company)s AND customer IN %(customers)s
				GROUP BY customer
				""",
				{"company": company, "customers": tuple(a["customer"] for a in top)},
			)
		)

	return [
		{
			"customer": a["customer"],
			"customer_name": a["customer_name"] or a["customer"],
			"amount": a["amount"],
			"invoices": len(a["invoices"]),
			"items": len(a["items"]),
			"share": a["amount"] / total * 100,
			"outstanding": flt(outstanding.get(a["customer"])),
		}
		for a in top
	]


def _ranked_by(sales, field):
	total = sum(flt(r.gross_amount) for r in sales) or 1
	agg = {}
	for r in sales:
		k = r.get(field) or _("Not Set")
		a = agg.setdefault(k, {"name": k, "amount": 0, "customers": set(), "invoices": set()})
		a["amount"] += flt(r.gross_amount)
		a["customers"].add(r.customer)
		a["invoices"].add(r.invoice)
	out = [
		{"name": a["name"], "amount": a["amount"], "customers": len(a["customers"]),
		 "invoices": len(a["invoices"]), "share": a["amount"] / total * 100}
		for a in agg.values()
	]
	return sorted(out, key=lambda a: a["amount"], reverse=True)[:TOP_N]


def _open_orders(f):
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
			soi.item_name,
			soi.stock_uom AS uom,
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
		GROUP BY soi.item_code, soi.item_name, soi.stock_uom
		ORDER BY pending_value DESC
		LIMIT {TOP_N}
		""",
		values,
		as_dict=True,
	)


def _register_preview(lines):
	latest = sorted(lines, key=lambda r: (getdate(r.posting_date), r.invoice), reverse=True)
	return {"rows": latest[:REGISTER_PREVIEW], "total_rows": len(lines)}
