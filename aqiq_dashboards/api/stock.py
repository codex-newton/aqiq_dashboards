# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Data source for the Stock Dashboard page.
#
# Current position (stock value, SKUs, warehouses, reorder alerts, slow movers)
# is read from Bin and is as at now. Movement figures come from Stock Ledger
# Entries inside the selected dates; Stock Reconciliation is left out.
#
# Transfers between warehouses are reported on their own (routes, items, recent
# entries). In the in / out figures they are:
#   - left out when looking at the whole company, since they only move stock
#     around and would otherwise inflate both in and out;
#   - counted when a Warehouse filter is set and the transfer crosses its
#     boundary, so a branch sees stock arriving from and leaving to other branches.

import frappe
from frappe import _
from frappe.utils import date_diff, flt, getdate

from aqiq_dashboards.api.utils import (
	TOP_N,
	bucket,
	check_access,
	company_currency,
	empty_buckets,
	parse_range,
	previous_range,
	split_other,
	trend_payload,
	tree_values,
)

TRANSFER_PURPOSES = ("Material Transfer", "Material Transfer for Manufacture", "Send to Subcontractor")


@frappe.whitelist()
def get_dashboard_data(company, from_date, to_date, period="Monthly", warehouse=None, item_group=None, **kwargs):
	check_access("Stock Ledger Entry")
	from_date, to_date, period = parse_range(from_date, to_date, period)

	f = frappe._dict(company=company, warehouse=warehouse, item_group=item_group, from_date=from_date, to_date=to_date)
	prev_from, prev_to = previous_range(from_date, to_date)
	prev = frappe._dict(f, from_date=prev_from, to_date=prev_to)

	daily = movement_by_date(f)
	prev_daily = movement_by_date(prev)
	position = bin_position(f)
	slow = _slow_movers(f, position)
	reorder = reorder_alerts(f)
	transfers = transfer_lines(f)
	prev_transfers = transfer_lines(prev)

	return {
		"currency": company_currency(company),
		"kpis": _kpis(f, daily, prev_daily, position, slow, reorder, transfers, prev_transfers),
		"trend": _trend(daily, transfers, from_date, to_date, period),
		"by_warehouse": _by_warehouse(f),
		"by_group": split_other([(p.item_group or _("Uncategorised"), flt(p.stock_value)) for p in _group_position(position)]),
		"top_value": sorted(position, key=lambda p: flt(p.stock_value), reverse=True)[:TOP_N],
		"most_received": movers(f, inward=True),
		"most_issued": movers(f, inward=False),
		"customer_returns": _returns(f, customer=True),
		"supplier_returns": _returns(f, customer=False),
		"slow_movers": sorted(slow, key=lambda s: flt(s.stock_value), reverse=True)[:TOP_N],
		"reorder": reorder[: TOP_N * 2],
		"transfer_routes": _transfer_routes(transfers),
		"transfer_items": _transfer_items(transfers),
		"transfer_recent": _transfer_recent(transfers),
	}


def _kpis(f, daily, prev_daily, position, slow, reorder, transfers, prev_transfers):
	stock_value = sum(flt(p.stock_value) for p in position)
	stock_out = sum(flt(r.out_value) for r in daily)
	days = date_diff(f.to_date, f.from_date) + 1
	daily_out = stock_out / days if days else 0

	return {
		"stock_value": stock_value,
		"skus": len([p for p in position if flt(p.actual_qty) > 0]),
		"negative": len([p for p in position if flt(p.actual_qty) < 0]),
		"warehouses": len({w for p in position for w in p.warehouses}),
		"stock_in": sum(flt(r.in_value) for r in daily),
		"stock_in_prev": sum(flt(r.in_value) for r in prev_daily),
		"stock_out": stock_out,
		"stock_out_prev": sum(flt(r.out_value) for r in prev_daily),
		"days_cover": (stock_value / daily_out) if daily_out else None,
		"below_reorder": len(reorder),
		"slow_value": sum(flt(s.stock_value) for s in slow),
		"slow_count": len(slow),
		"transfer_value": sum(flt(t.amount) for t in transfers),
		"transfer_value_prev": sum(flt(t.amount) for t in prev_transfers),
		"transfer_entries": len({t.entry for t in transfers}),
	}


# ---------- shared SQL pieces ----------


def _sle_conditions(f, alias="sle"):
	transfer = f"({alias}.voucher_type != 'Stock Entry' OR se.purpose IS NULL OR se.purpose NOT IN %(transfers)s"
	if f.warehouse:
		# keep transfers that cross the selected warehouse boundary
		transfer += """ OR NOT EXISTS (
			SELECT 1 FROM `tabStock Entry Detail` sed
			WHERE sed.parent = se.name
				AND sed.s_warehouse IN %(warehouses)s
				AND sed.t_warehouse IN %(warehouses)s)"""
	transfer += ")"

	cond = [
		f"{alias}.is_cancelled = 0",
		f"{alias}.company = %(company)s",
		f"{alias}.posting_date BETWEEN %(from_date)s AND %(to_date)s",
		f"{alias}.voucher_type != 'Stock Reconciliation'",
		transfer,
	]
	if f.warehouse:
		cond.append(f"{alias}.warehouse IN %(warehouses)s")
	if f.item_group:
		cond.append("i.item_group IN %(item_groups)s")
	return " AND ".join(cond)


def _sle_joins(alias="sle"):
	return f"""
		INNER JOIN `tabItem` i ON i.name = {alias}.item_code
		LEFT JOIN `tabStock Entry` se ON se.name = {alias}.voucher_no AND {alias}.voucher_type = 'Stock Entry'
	"""


def _values(f):
	v = dict(f)
	v["transfers"] = TRANSFER_PURPOSES
	if f.warehouse:
		v["warehouses"] = tree_values("Warehouse", f.warehouse)
	if f.item_group:
		v["item_groups"] = tree_values("Item Group", f.item_group)
	return v


def _bin_conditions(f):
	cond = ["w.company = %(company)s"]
	if f.warehouse:
		cond.append("b.warehouse IN %(warehouses)s")
	if f.item_group:
		cond.append("i.item_group IN %(item_groups)s")
	return " AND ".join(cond)


# ---------- movement ----------


def movement_by_date(f):
	return frappe.db.sql(
		f"""
		SELECT
			sle.posting_date,
			SUM(CASE WHEN sle.actual_qty > 0 THEN sle.stock_value_difference ELSE 0 END) AS in_value,
			SUM(CASE WHEN sle.actual_qty < 0 THEN -sle.stock_value_difference ELSE 0 END) AS out_value
		FROM `tabStock Ledger Entry` sle
		{_sle_joins()}
		WHERE {_sle_conditions(f)}
		GROUP BY sle.posting_date
		""",
		_values(f),
		as_dict=True,
	)


def _trend(daily, transfers, from_date, to_date, period):
	series = ("stock_in", "stock_out", "transfers")
	buckets = empty_buckets(from_date, to_date, period, series)
	for r in daily:
		b = buckets.get(bucket(r.posting_date, period)[0])
		if b:
			b["stock_in"] += flt(r.in_value)
			b["stock_out"] += flt(r.out_value)
	for t in transfers:
		b = buckets.get(bucket(t.posting_date, period)[0])
		if b:
			b["transfers"] += flt(t.amount)
	return trend_payload(buckets, series)


def movers(f, inward, top=TOP_N):
	"""Most received (purchases, production) or most issued (sales, consumption) by stock qty."""
	sign = "sle.actual_qty > 0" if inward else "sle.actual_qty < 0"
	# returns are shown separately, so leave them out of plain in/out
	exclude_returns = (
		"sle.voucher_type NOT IN ('Delivery Note', 'Sales Invoice')"
		if inward
		else "sle.voucher_type NOT IN ('Purchase Receipt', 'Purchase Invoice')"
	)
	return frappe.db.sql(
		f"""
		SELECT
			sle.item_code,
			i.item_name,
			i.stock_uom AS uom,
			ABS(SUM(sle.actual_qty)) AS qty,
			ABS(SUM(sle.stock_value_difference)) AS amount,
			COUNT(DISTINCT sle.voucher_no) AS docs
		FROM `tabStock Ledger Entry` sle
		{_sle_joins()}
		WHERE {_sle_conditions(f)} AND {sign} AND {exclude_returns}
		GROUP BY sle.item_code, i.item_name, i.stock_uom
		ORDER BY qty DESC
		LIMIT {int(top)}
		""",
		_values(f),
		as_dict=True,
	)


def _returns(f, customer):
	"""Customer returns = stock back in on sales documents; supplier returns = stock out on purchase documents."""
	cond = (
		"sle.voucher_type IN ('Delivery Note', 'Sales Invoice') AND sle.actual_qty > 0"
		if customer
		else "sle.voucher_type IN ('Purchase Receipt', 'Purchase Invoice') AND sle.actual_qty < 0"
	)
	return frappe.db.sql(
		f"""
		SELECT
			sle.item_code,
			i.item_name,
			i.stock_uom AS uom,
			ABS(SUM(sle.actual_qty)) AS qty,
			ABS(SUM(sle.stock_value_difference)) AS amount,
			COUNT(DISTINCT sle.voucher_no) AS docs
		FROM `tabStock Ledger Entry` sle
		{_sle_joins()}
		WHERE {_sle_conditions(f)} AND {cond}
		GROUP BY sle.item_code, i.item_name, i.stock_uom
		ORDER BY qty DESC
		LIMIT {TOP_N}
		""",
		_values(f),
		as_dict=True,
	)


# ---------- transfers between warehouses ----------


def transfer_lines(f):
	"""Every transfer line in the period; with a Warehouse filter, only lines touching it."""
	values = _values(f)
	cond = [
		"se.docstatus = 1",
		"se.company = %(company)s",
		"se.purpose IN %(transfers)s",
		"se.posting_date BETWEEN %(from_date)s AND %(to_date)s",
		"IFNULL(sed.s_warehouse, '') != ''",
		"IFNULL(sed.t_warehouse, '') != ''",
	]
	if f.warehouse:
		cond.append("(sed.s_warehouse IN %(warehouses)s OR sed.t_warehouse IN %(warehouses)s)")
	if f.item_group:
		cond.append("i.item_group IN %(item_groups)s")

	return frappe.db.sql(
		f"""
		SELECT
			se.name AS entry,
			se.posting_date,
			se.purpose,
			se.owner,
			sed.s_warehouse,
			sed.t_warehouse,
			sed.item_code,
			i.item_name,
			i.stock_uom AS uom,
			sed.transfer_qty AS qty,
			sed.amount
		FROM `tabStock Entry Detail` sed
		INNER JOIN `tabStock Entry` se ON se.name = sed.parent
		INNER JOIN `tabItem` i ON i.name = sed.item_code
		WHERE {" AND ".join(cond)}
		""",
		values,
		as_dict=True,
	)


def _transfer_routes(transfers):
	agg = {}
	for t in transfers:
		key = (t.s_warehouse, t.t_warehouse)
		a = agg.setdefault(key, {"from": t.s_warehouse, "to": t.t_warehouse, "amount": 0, "entries": set(), "items": set()})
		a["amount"] += flt(t.amount)
		a["entries"].add(t.entry)
		a["items"].add(t.item_code)
	out = [
		{"from": a["from"], "to": a["to"], "amount": a["amount"], "entries": len(a["entries"]), "items": len(a["items"])}
		for a in agg.values()
	]
	return sorted(out, key=lambda a: a["amount"], reverse=True)[:TOP_N]


def _transfer_items(transfers):
	agg = {}
	for t in transfers:
		a = agg.setdefault(
			t.item_code,
			{"item_code": t.item_code, "item_name": t.item_name, "uom": t.uom, "qty": 0, "amount": 0, "docs": set()},
		)
		a["qty"] += flt(t.qty)
		a["amount"] += flt(t.amount)
		a["docs"].add(t.entry)
	for a in agg.values():
		a["docs"] = len(a["docs"])
	return sorted(agg.values(), key=lambda a: a["qty"], reverse=True)[:TOP_N]


def _transfer_recent(transfers):
	agg = {}
	for t in transfers:
		a = agg.setdefault(
			t.entry,
			{"entry": t.entry, "posting_date": t.posting_date, "purpose": t.purpose, "owner": t.owner,
			 "from": set(), "to": set(), "lines": 0, "amount": 0},
		)
		a["from"].add(t.s_warehouse)
		a["to"].add(t.t_warehouse)
		a["lines"] += 1
		a["amount"] += flt(t.amount)

	rows = sorted(agg.values(), key=lambda a: (getdate(a["posting_date"]), a["entry"]), reverse=True)[:TOP_N]
	for a in rows:
		a["from"] = ", ".join(sorted(a["from"]))
		a["to"] = ", ".join(sorted(a["to"]))
	return rows


# ---------- current position ----------


def bin_position(f):
	rows = frappe.db.sql(
		f"""
		SELECT
			b.item_code,
			i.item_name,
			i.item_group,
			i.stock_uom AS uom,
			SUM(b.actual_qty) AS actual_qty,
			SUM(b.projected_qty) AS projected_qty,
			SUM(b.stock_value) AS stock_value,
			GROUP_CONCAT(DISTINCT CASE WHEN b.actual_qty != 0 THEN b.warehouse END SEPARATOR '||') AS wh
		FROM `tabBin` b
		INNER JOIN `tabWarehouse` w ON w.name = b.warehouse
		INNER JOIN `tabItem` i ON i.name = b.item_code
		WHERE {_bin_conditions(f)}
		GROUP BY b.item_code, i.item_name, i.item_group, i.stock_uom
		HAVING SUM(b.actual_qty) != 0 OR SUM(b.stock_value) != 0
		""",
		_values(f),
		as_dict=True,
	)
	for r in rows:
		r.warehouses = [w for w in (r.pop("wh") or "").split("||") if w]
	return rows


def _group_position(position):
	agg = {}
	for p in position:
		g = p.item_group or _("Uncategorised")
		agg.setdefault(g, frappe._dict(item_group=g, stock_value=0))
		agg[g].stock_value += flt(p.stock_value)
	return list(agg.values())


def _by_warehouse(f):
	rows = frappe.db.sql(
		f"""
		SELECT
			b.warehouse,
			w.warehouse_name,
			SUM(b.stock_value) AS stock_value,
			SUM(CASE WHEN b.actual_qty > 0 THEN 1 ELSE 0 END) AS skus
		FROM `tabBin` b
		INNER JOIN `tabWarehouse` w ON w.name = b.warehouse
		INNER JOIN `tabItem` i ON i.name = b.item_code
		WHERE {_bin_conditions(f)}
		GROUP BY b.warehouse, w.warehouse_name
		HAVING SUM(b.stock_value) != 0
		ORDER BY stock_value DESC
		""",
		_values(f),
		as_dict=True,
	)
	return rows[:TOP_N]


def _slow_movers(f, position):
	"""Items holding stock now with no outward movement in the selected dates."""
	in_stock = {p.item_code: p for p in position if flt(p.actual_qty) > 0}
	if not in_stock:
		return []

	moved = {
		r[0]
		for r in frappe.db.sql(
			f"""
			SELECT DISTINCT sle.item_code
			FROM `tabStock Ledger Entry` sle
			{_sle_joins()}
			WHERE {_sle_conditions(f)} AND sle.actual_qty < 0
			""",
			_values(f),
		)
	}
	slow = [p for code, p in in_stock.items() if code not in moved]
	if not slow:
		return []

	top = sorted(slow, key=lambda p: flt(p.stock_value), reverse=True)[:TOP_N]
	last_out = dict(
		frappe.db.sql(
			"""
			SELECT item_code, MAX(posting_date)
			FROM `tabStock Ledger Entry`
			WHERE is_cancelled = 0 AND company = %(company)s AND actual_qty < 0 AND item_code IN %(items)s
			GROUP BY item_code
			""",
			{"company": f.company, "items": tuple(p.item_code for p in top)},
		)
	)
	for p in slow:
		p.last_out = last_out.get(p.item_code)
	return slow


def reorder_alerts(f):
	"""Warehouse/item pairs whose projected qty has fallen to or below the Item Reorder level."""
	return frappe.db.sql(
		f"""
		SELECT
			ir.parent AS item_code,
			i.item_name,
			i.stock_uom AS uom,
			ir.warehouse,
			ir.warehouse_reorder_level AS reorder_level,
			ir.warehouse_reorder_qty AS reorder_qty,
			ir.material_request_type,
			COALESCE(b.actual_qty, 0) AS actual_qty,
			COALESCE(b.projected_qty, 0) AS projected_qty,
			ir.warehouse_reorder_level - COALESCE(b.projected_qty, 0) AS shortfall
		FROM `tabItem Reorder` ir
		INNER JOIN `tabItem` i ON i.name = ir.parent AND i.disabled = 0
		INNER JOIN `tabWarehouse` w ON w.name = ir.warehouse
		LEFT JOIN `tabBin` b ON b.item_code = ir.parent AND b.warehouse = ir.warehouse
		WHERE ir.parenttype = 'Item'
			AND w.company = %(company)s
			AND ir.warehouse_reorder_level > 0
			AND COALESCE(b.projected_qty, 0) <= ir.warehouse_reorder_level
			{"AND ir.warehouse IN %(warehouses)s" if f.warehouse else ""}
			{"AND i.item_group IN %(item_groups)s" if f.item_group else ""}
		ORDER BY shortfall DESC
		""",
		_values(f),
		as_dict=True,
	)
