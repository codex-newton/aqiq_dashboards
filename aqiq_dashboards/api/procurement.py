# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Data source for the Procurement Dashboard page.
# Line-level figures come from the Procurement Register report so the
# dashboard and the register always agree (same received date, same VAT
# apportioning, same return handling).

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from aqiq_dashboards.api.utils import (
	TOP_N,
	check_access,
	company_currency,
	empty_buckets,
	bucket,
	parse_range,
	previous_range,
	rank_items,
	split_other,
	trend_payload,
	tree_values,
)
from aqiq_dashboards.aqiq_dashboards.report.procurement_register.procurement_register import (
	get_data as get_register_lines,
)

REGISTER_PREVIEW = 50


@frappe.whitelist()
def get_dashboard_data(company, from_date, to_date, period="Monthly", supplier=None, item_group=None, **kwargs):
	check_access("Purchase Invoice")
	from_date, to_date, period = parse_range(from_date, to_date, period)

	lines = _lines(company, from_date, to_date, supplier, item_group)
	purchases = [r for r in lines if not r.is_return]
	returns = [r for r in lines if r.is_return]

	prev_from, prev_to = previous_range(from_date, to_date)
	prev_purchases = [r for r in _lines(company, prev_from, prev_to, supplier, item_group) if not r.is_return]

	top_value, top_qty = rank_items(purchases, doc_field="purchase_invoice")
	top_returned, _unused = rank_items(returns, doc_field="purchase_invoice", absolute=True)

	return {
		"currency": company_currency(company),
		"kpis": _kpis(company, purchases, returns, prev_purchases, supplier),
		"trend": _trend(purchases, returns, from_date, to_date, period),
		"top_items_value": top_value,
		"top_items_qty": top_qty,
		"top_returned": top_returned,
		"top_suppliers": _top_suppliers(purchases),
		"item_groups": split_other(_sum_by(purchases, "item_group").items()),
		"open_orders": _open_orders(company, supplier, item_group),
		"price_changes": price_changes(purchases, prev_purchases),
		"register": _register_preview(lines),
	}


def price_changes(purchases, prev_purchases, top=TOP_N):
	"""Average purchase rate per stock unit (excl. VAT) now vs the previous period, for items bought in both."""

	def avg_rates(rows):
		agg = {}
		for r in rows:
			a = agg.setdefault(r.item_code, {"item_name": r.item_name, "uom": r.stock_uom, "qty": 0, "net": 0})
			a["qty"] += flt(r.stock_qty)
			a["net"] += flt(r.net_amount)
		return {k: a for k, a in agg.items() if a["qty"] > 0}

	now, before = avg_rates(purchases), avg_rates(prev_purchases)
	out = []
	for code, a in now.items():
		b = before.get(code)
		if not b:
			continue
		rate, prev_rate = a["net"] / a["qty"], b["net"] / b["qty"]
		if not prev_rate:
			continue
		change = (rate - prev_rate) / prev_rate * 100
		if abs(change) < 0.05:
			continue
		out.append({
			"item_code": code, "item_name": a["item_name"], "uom": a["uom"],
			"rate": rate, "prev_rate": prev_rate, "change": change,
			"qty": a["qty"], "impact": (rate - prev_rate) * a["qty"],
		})

	up = sorted([o for o in out if o["change"] > 0], key=lambda o: o["impact"], reverse=True)[:top]
	down = sorted([o for o in out if o["change"] < 0], key=lambda o: o["impact"])[:top]
	return {"up": up, "down": down}


def _lines(company, from_date, to_date, supplier, item_group):
	return get_register_lines(
		frappe._dict(
			company=company,
			from_date=from_date,
			to_date=to_date,
			supplier=supplier,
			item_group=item_group,
			include_returns=1,
		)
	)


def _sum_by(rows, field):
	out = {}
	for r in rows:
		k = r.get(field) or _("Uncategorised")
		out[k] = out.get(k, 0) + flt(r.gross_amount)
	return out


def _kpis(company, purchases, returns, prev_purchases, supplier):
	total = sum(flt(r.gross_amount) for r in purchases)
	returned = abs(sum(flt(r.gross_amount) for r in returns))
	invoices = len({r.purchase_invoice for r in purchases})

	payable = frappe.db.sql(
		f"""
		SELECT SUM(outstanding_amount) AS amount, COUNT(name) AS count
		FROM `tabPurchase Invoice`
		WHERE docstatus = 1 AND company = %(company)s AND outstanding_amount > 0
			{"AND supplier = %(supplier)s" if supplier else ""}
		""",
		{"company": company, "supplier": supplier},
		as_dict=True,
	)[0]

	return {
		"total": total,
		"total_prev": sum(flt(r.gross_amount) for r in prev_purchases),
		"net": sum(flt(r.net_amount) for r in purchases),
		"vat": sum(flt(r.vat_amount) for r in purchases),
		"invoices": invoices,
		"invoices_prev": len({r.purchase_invoice for r in prev_purchases}),
		"suppliers": len({r.supplier for r in purchases}),
		"items": len({r.item_code for r in purchases}),
		"avg_invoice": total / invoices if invoices else 0,
		"returns": returned,
		"return_rate": (returned / total * 100) if total else 0,
		"payable": flt(payable.amount),
		"payable_count": payable.count or 0,
	}


def _trend(purchases, returns, from_date, to_date, period):
	series = ("purchases", "returns")
	buckets = empty_buckets(from_date, to_date, period, series)
	for r in purchases:
		b = buckets.get(bucket(r.received_date, period)[0])
		if b:
			b["purchases"] += flt(r.gross_amount)
	for r in returns:
		b = buckets.get(bucket(r.received_date, period)[0])
		if b:
			b["returns"] += abs(flt(r.gross_amount))
	return trend_payload(buckets, series)


def _top_suppliers(purchases):
	total = sum(flt(r.gross_amount) for r in purchases) or 1
	agg = {}
	for r in purchases:
		a = agg.setdefault(r.supplier, {"supplier": r.supplier, "amount": 0, "invoices": set(), "items": set()})
		a["amount"] += flt(r.gross_amount)
		a["invoices"].add(r.purchase_invoice)
		a["items"].add(r.item_code)

	names = dict(
		frappe.get_all("Supplier", filters={"name": ["in", list(agg)]}, fields=["name", "supplier_name"], as_list=True)
	) if agg else {}

	out = [
		{
			"supplier": a["supplier"],
			"supplier_name": names.get(a["supplier"]) or a["supplier"],
			"amount": a["amount"],
			"invoices": len(a["invoices"]),
			"items": len(a["items"]),
			"share": a["amount"] / total * 100,
		}
		for a in agg.values()
	]
	return sorted(out, key=lambda a: a["amount"], reverse=True)[:TOP_N]


def _open_orders(company, supplier=None, item_group=None):
	"""Items still awaiting receipt on submitted, open Purchase Orders (not date bound)."""
	conditions = [
		"po.docstatus = 1",
		"po.company = %(company)s",
		"po.status NOT IN ('Closed', 'Completed', 'On Hold')",
		"poi.qty > poi.received_qty",
	]
	values = {"company": company, "today": nowdate()}
	if supplier:
		conditions.append("po.supplier = %(supplier)s")
		values["supplier"] = supplier
	if item_group:
		conditions.append("poi.item_group IN %(item_groups)s")
		values["item_groups"] = tree_values("Item Group", item_group)

	return frappe.db.sql(
		f"""
		SELECT
			poi.item_code,
			poi.item_name,
			poi.stock_uom AS uom,
			COUNT(DISTINCT po.name) AS orders,
			SUM(poi.stock_qty) AS ordered_qty,
			SUM(poi.received_qty * poi.conversion_factor) AS received_qty,
			SUM((poi.qty - poi.received_qty) * poi.conversion_factor) AS pending_qty,
			SUM((poi.qty - poi.received_qty) * poi.base_net_rate) AS pending_value,
			MIN(poi.schedule_date) AS next_due,
			SUM(CASE WHEN poi.schedule_date < %(today)s THEN 1 ELSE 0 END) AS overdue_lines
		FROM `tabPurchase Order Item` poi
		INNER JOIN `tabPurchase Order` po ON po.name = poi.parent
		WHERE {" AND ".join(conditions)}
		GROUP BY poi.item_code, poi.item_name, poi.stock_uom
		ORDER BY pending_value DESC
		LIMIT {TOP_N}
		""",
		values,
		as_dict=True,
	)


def _register_preview(lines):
	latest = sorted(lines, key=lambda r: (getdate(r.received_date), r.purchase_invoice), reverse=True)
	return {"rows": latest[:REGISTER_PREVIEW], "total_rows": len(lines)}
