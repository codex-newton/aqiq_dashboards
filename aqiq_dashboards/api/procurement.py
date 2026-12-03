# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Data source for the Procurement Dashboard page.
#
# Aggregated in SQL on Purchase Invoice lines, using the same rules as the
# Procurement Register so the two agree:
#   received date = linked Purchase Receipt posting date, else invoice date
#   amount incl. VAT = line net amount grossed up by the invoice's added taxes
#   (Total / Valuation and Total) over its net total; deductions such as
#   withholding are excluded.

import frappe
from frappe.utils import flt, nowdate

from aqiq_dashboards.api.utils import (
	TOP_N,
	cached,
	check_access,
	company_currency,
	fold_trend,
	parse_range,
	previous_range,
	rollup_items,
	split_other,
	tree_values,
	trend_grain,
	trend_scope,
)

GROSS = "pii.base_net_amount * (1 + IFNULL(pi.base_taxes_and_charges_added / NULLIF(pi.base_net_total, 0), 0))"
RECEIVED = "COALESCE(pr.posting_date, pi.posting_date)"
SOURCE = """`tabPurchase Invoice Item` pii
	INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
	LEFT JOIN `tabPurchase Receipt` pr ON pr.name = pii.purchase_receipt AND pr.docstatus = 1"""
REGISTER_PREVIEW = 15


@frappe.whitelist()
def get_dashboard_data(company, from_date, to_date, period="Monthly", supplier=None, item_group=None, refresh=0, **kwargs):
	v = check_access("Purchase Invoice", company, dashboard="procurement", supplier=("Supplier", supplier), item_group=("Item Group", item_group))
	from_date, to_date, period = parse_range(from_date, to_date, period)
	f = frappe._dict(company=company, from_date=from_date, to_date=to_date, supplier=v.supplier, item_group=v.item_group)
	return cached("procurement", dict(f, period=period), lambda: build(f, period), refresh)


def build(f, period):
	prev_from, prev_to = previous_range(f.from_date, f.to_date, period)
	prev = frappe._dict(f, from_date=prev_from, to_date=prev_to)
	tf = trend_scope(f, period)
	items = item_rollup(f)
	k = kpis(f, prev)

	return {
		"currency": company_currency(f.company),
		"kpis": k,
		"trend": fold_trend(by_date(tf), "received_date", {"purchases": "purchases", "returns": "returns"},
			tf.from_date, tf.to_date, trend_grain(period, tf.from_date, tf.to_date)),
		"delivery": supplier_delivery(f),
		"top_items_value": items["top_value"],
		"top_items_qty": items["top_qty"],
		"top_returned": items["returned"],
		"top_suppliers": top_suppliers(f, k["total"]),
		"item_groups": split_other(items["groups"]),
		"open_orders": open_orders(f),
		"price_changes": price_changes(f, prev),
		"register": register_preview(f, items["lines"]),
	}


def where(f):
	values = dict(f)
	cond = [
		"pi.docstatus = 1",
		"pi.company = %(company)s",
		f"{RECEIVED} BETWEEN %(from_date)s AND %(to_date)s",
	]
	if f.supplier:
		cond.append("pi.supplier = %(supplier)s")
	if f.item_group:
		cond.append("pii.item_group IN %(item_groups)s")
		values["item_groups"] = tree_values("Item Group", f.item_group)
	return " AND ".join(cond), values


def totals(f):
	w, values = where(f)
	return frappe.db.sql(
		f"""
		SELECT
			SUM(CASE WHEN pi.is_return = 0 THEN {GROSS} ELSE 0 END) AS purchases,
			-SUM(CASE WHEN pi.is_return = 1 THEN {GROSS} ELSE 0 END) AS returns,
			SUM(CASE WHEN pi.is_return = 0 THEN pii.base_net_amount ELSE 0 END) AS net,
			SUM(pii.base_net_amount) AS net_after_returns,
			COUNT(DISTINCT CASE WHEN pi.is_return = 0 THEN pi.name END) AS invoices,
			COUNT(DISTINCT CASE WHEN pi.is_return = 0 THEN pi.supplier END) AS suppliers,
			COUNT(DISTINCT CASE WHEN pi.is_return = 0 THEN pii.item_code END) AS items
		FROM {SOURCE}
		WHERE {w}
		""",
		values,
		as_dict=True,
	)[0]


def kpis(f, prev):
	now, before = totals(f), totals(prev)
	total, invoices = flt(now.purchases), now.invoices or 0

	# net of debit notes, matching the Accounting dashboard
	payable = frappe.db.sql(
		f"""
		SELECT SUM(outstanding_amount) AS amount,
			SUM(CASE WHEN outstanding_amount > 0 THEN 1 ELSE 0 END) AS count,
			SUM(CASE WHEN outstanding_amount > 0 AND due_date < %(today)s THEN outstanding_amount ELSE 0 END) AS overdue
		FROM `tabPurchase Invoice`
		WHERE docstatus = 1 AND company = %(company)s AND outstanding_amount != 0
			{"AND supplier = %(supplier)s" if f.supplier else ""}
		""",
		{"company": f.company, "supplier": f.supplier, "today": nowdate()},
		as_dict=True,
	)[0]

	return {
		"total": total,
		"total_prev": flt(before.purchases),
		"net": flt(now.net),
		"net_after_returns": flt(now.net_after_returns),
		"vat": total - flt(now.net),
		"invoices": invoices,
		"invoices_prev": before.invoices or 0,
		"suppliers": now.suppliers or 0,
		"items": now.items or 0,
		"avg_invoice": total / invoices if invoices else 0,
		"returns": flt(now.returns),
		"return_rate": (flt(now.returns) / total * 100) if total else 0,
		"payable": flt(payable.amount),
		"payable_overdue": flt(payable.overdue),
		"payable_count": payable.count or 0,
	}


def by_date(f):
	w, values = where(f)
	return frappe.db.sql(
		f"""
		SELECT
			{RECEIVED} AS received_date,
			SUM(CASE WHEN pi.is_return = 0 THEN {GROSS} ELSE 0 END) AS purchases,
			-SUM(CASE WHEN pi.is_return = 1 THEN {GROSS} ELSE 0 END) AS returns,
			SUM(pii.base_net_amount) AS net
		FROM {SOURCE}
		WHERE {w}
		GROUP BY received_date
		""",
		values,
		as_dict=True,
	)


def item_rollup(f, top=TOP_N):
	"""One grouped scan of invoice lines for every item-level figure."""
	w, values = where(f)
	rows = frappe.db.sql(
		f"""
		SELECT
			pii.item_code,
			pii.item_group,
			pi.is_return,
			MAX(pii.item_name) AS item_name,
			MAX(pii.stock_uom) AS uom,
			SUM(pii.stock_qty) AS qty,
			SUM({GROSS}) AS amount,
			COUNT(DISTINCT pi.name) AS docs,
			COUNT(*) AS line_count
		FROM {SOURCE}
		WHERE {w}
		GROUP BY pii.item_code, pii.item_group, pi.is_return
		""",
		values,
		as_dict=True,
	)
	return rollup_items(rows, top)


def top_suppliers(f, total, top=TOP_N):
	w, values = where(f)
	rows = frappe.db.sql(
		f"""
		SELECT
			pi.supplier,
			MAX(pi.supplier_name) AS supplier_name,
			SUM({GROSS}) AS amount,
			COUNT(DISTINCT pi.name) AS invoices,
			COUNT(DISTINCT pii.item_code) AS items
		FROM {SOURCE}
		WHERE {w} AND pi.is_return = 0
		GROUP BY pi.supplier
		ORDER BY amount DESC
		LIMIT {int(top)}
		""",
		values,
		as_dict=True,
	)
	total = flt(total) or 1
	for r in rows:
		r.share = flt(r.amount) / total * 100
	return rows


def supplier_delivery(f, top=TOP_N):
	"""On-time receipt: Purchase Receipt date vs the Purchase Order line's expected date."""
	values = dict(f)
	cond = [
		"pr.docstatus = 1",
		"pr.is_return = 0",
		"pr.company = %(company)s",
		"pr.posting_date BETWEEN %(from_date)s AND %(to_date)s",
	]
	if f.supplier:
		cond.append("pr.supplier = %(supplier)s")
	if f.item_group:
		cond.append("pri.item_group IN %(item_groups)s")
		values["item_groups"] = tree_values("Item Group", f.item_group)
	rows = frappe.db.sql(
		f"""
		SELECT
			pr.supplier,
			MAX(pr.supplier_name) AS supplier_name,
			COUNT(*) AS line_count,
			SUM(CASE WHEN pr.posting_date <= poi.schedule_date THEN 1 ELSE 0 END) AS on_time,
			AVG(CASE WHEN pr.posting_date > poi.schedule_date
				THEN DATEDIFF(pr.posting_date, poi.schedule_date) END) AS avg_days_late
		FROM `tabPurchase Receipt Item` pri
		INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
		INNER JOIN `tabPurchase Order Item` poi ON poi.name = pri.purchase_order_item
		WHERE {" AND ".join(cond)}
		GROUP BY pr.supplier
		""",
		values,
		as_dict=True,
	)
	total = sum(r.line_count for r in rows)
	on_time = sum(flt(r.on_time) for r in rows)
	for r in rows:
		r.rate = flt(r.on_time) / r.line_count * 100 if r.line_count else 0
	return {
		"rate": (on_time / total * 100) if total else None,
		"lines": total,
		"suppliers": sorted(rows, key=lambda r: r.line_count, reverse=True)[:top],
	}


def price_changes(f, prev, top=TOP_N):
	"""Average net cost per stock unit now vs the previous period, for items bought in both."""

	def rates(scope):
		w, values = where(scope)
		return {
			r.item_code: r
			for r in frappe.db.sql(
				f"""
				SELECT pii.item_code, MAX(pii.item_name) AS item_name, MAX(pii.stock_uom) AS uom,
					SUM(pii.stock_qty) AS qty, SUM(pii.base_net_amount) AS net
				FROM {SOURCE}
				WHERE {w} AND pi.is_return = 0
				GROUP BY pii.item_code
				HAVING SUM(pii.stock_qty) > 0
				""",
				values,
				as_dict=True,
			)
		}

	now, before = rates(f), rates(prev)
	out = []
	for code, a in now.items():
		b = before.get(code)
		if not b or not flt(b.net):
			continue
		rate, prev_rate = flt(a.net) / flt(a.qty), flt(b.net) / flt(b.qty)
		change = (rate - prev_rate) / prev_rate * 100
		if abs(change) < 0.05:
			continue
		out.append({
			"item_code": code, "item_name": a.item_name, "uom": a.uom,
			"rate": rate, "prev_rate": prev_rate, "change": change,
			"qty": flt(a.qty), "impact": (rate - prev_rate) * flt(a.qty),
		})

	up = sorted([o for o in out if o["change"] > 0], key=lambda o: o["impact"], reverse=True)[:top]
	down = sorted([o for o in out if o["change"] < 0], key=lambda o: o["impact"])[:top]
	return {"up": up, "down": down}


def open_orders(f, top=TOP_N):
	"""Items still awaiting receipt on submitted, open Purchase Orders (not date bound)."""
	conditions = [
		"po.docstatus = 1",
		"po.company = %(company)s",
		"po.status NOT IN ('Closed', 'Completed', 'On Hold')",
		"poi.qty > poi.received_qty",
	]
	values = {"company": f.company, "today": nowdate()}
	if f.supplier:
		conditions.append("po.supplier = %(supplier)s")
		values["supplier"] = f.supplier
	if f.item_group:
		conditions.append("poi.item_group IN %(item_groups)s")
		values["item_groups"] = tree_values("Item Group", f.item_group)

	return frappe.db.sql(
		f"""
		SELECT
			poi.item_code,
			MAX(poi.item_name) AS item_name,
			MAX(poi.stock_uom) AS uom,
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
		GROUP BY poi.item_code
		ORDER BY pending_value DESC
		LIMIT {int(top)}
		""",
		values,
		as_dict=True,
	)


def register_preview(f, total_lines):
	w, values = where(f)
	rows = frappe.db.sql(
		f"""
		SELECT {RECEIVED} AS received_date, pi.name AS purchase_invoice, pi.supplier, pi.is_return,
			pii.item_code, pii.item_name, pii.qty, pii.uom, {GROSS} AS gross_amount
		FROM {SOURCE}
		WHERE {w}
		ORDER BY received_date DESC, pi.name DESC, pii.idx
		LIMIT {REGISTER_PREVIEW}
		""",
		values,
		as_dict=True,
	)
	return {"rows": rows, "total_rows": total_lines}
