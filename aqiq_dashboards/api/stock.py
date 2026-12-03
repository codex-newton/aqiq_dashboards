# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Data source for the Stock Dashboard page. Everything is aggregated in SQL.
#
# Current position (stock value, items, warehouses, reorder alerts, slow movers)
# is read from Bin and is as at now. Movement comes from Stock Ledger Entries in
# the selected dates; Stock Reconciliation is left out.
#
# Transfers between warehouses are reported on their own. In the in / out
# figures they are left out company-wide (they only move stock around), but
# with a Warehouse filter, transfers crossing that warehouse's boundary count,
# so a branch sees stock arriving from and leaving to other branches.

import frappe
from frappe.utils import add_days, flt

from aqiq_dashboards.api.utils import (
	TOP_N,
	cached,
	check_access,
	company_currency,
	fold_trend,
	parse_range,
	previous_range,
	split_other,
	tree_values,
	trend_grain,
	trend_scope,
)

TRANSFER_PURPOSES = ("Material Transfer", "Material Transfer for Manufacture", "Send to Subcontractor")


@frappe.whitelist()
def get_dashboard_data(company, from_date, to_date, period="Monthly", warehouse=None, item_group=None, refresh=0, **kwargs):
	v = check_access("Stock Ledger Entry", company, dashboard="stock", warehouse=("Warehouse", warehouse), item_group=("Item Group", item_group))
	from_date, to_date, period = parse_range(from_date, to_date, period)
	f = frappe._dict(company=company, warehouse=v.warehouse, item_group=v.item_group, from_date=from_date, to_date=to_date)
	return cached("stock", dict(f, period=period), lambda: build(f, period), refresh)


def build(f, period):
	prev_from, prev_to = previous_range(f.from_date, f.to_date, period)
	prev = frappe._dict(f, from_date=prev_from, to_date=prev_to)
	tf = trend_scope(f, period)

	daily = movement_by_date(f)
	transfers_daily = transfers_by_date(f)
	trend_daily = daily if tf is f else movement_by_date(tf)
	trend_transfers = transfers_daily if tf is f else transfers_by_date(tf)
	pos = position(f)
	slow = slow_movers(f)
	reorder = reorder_alerts(f)
	moves = movement_rollup(f)

	stock_in = sum(flt(r.in_value) for r in daily)
	stock_out = sum(flt(r.out_value) for r in daily)
	prev_move = movement_totals(prev)
	transfer_value = sum(flt(r.amount) for r in transfers_daily)
	# days of cover uses the last 90 days of issues, so it is stable whatever the period
	cover_out = flt(movement_totals(frappe._dict(f, from_date=add_days(f.to_date, -89))).out_value)
	daily_out = cover_out / 90

	return {
		"currency": company_currency(f.company),
		"kpis": {
			"stock_value": flt(pos.stock_value),
			"skus": pos.skus or 0,
			"negative": pos.negative or 0,
			"warehouses": pos.warehouses or 0,
			"stock_in": stock_in,
			"stock_in_prev": flt(prev_move.in_value),
			"stock_out": stock_out,
			"stock_out_prev": flt(prev_move.out_value),
			"transfer_value": transfer_value,
			"transfer_value_prev": transfers_total(prev),
			"transfer_entries": sum(r.entries for r in transfers_daily),
			"days_cover": (flt(pos.stock_value) / daily_out) if daily_out else None,
			"below_reorder": reorder["count"],
			"out_of_stock": reorder["out_of_stock"],
			"slow_value": slow["value"],
			"slow_count": slow["count"],
		},
		"trend": _trend(trend_daily, trend_transfers, tf.from_date, tf.to_date, trend_grain(period, tf.from_date, tf.to_date)),
		"by_warehouse": by_warehouse(f),
		"by_group": split_other(by_item_group(f)),
		"top_value": top_value(f),
		"most_received": moves["received"],
		"most_issued": moves["issued"],
		"customer_returns": moves["customer_returns"],
		"supplier_returns": moves["supplier_returns"],
		"slow_movers": slow["rows"],
		"reorder": reorder["rows"],
		"transfer_routes": transfer_routes(f),
		"transfer_items": transfer_items(f),
		"transfer_recent": transfer_recent(f),
	}


# ---------- shared SQL pieces ----------


def _values(f):
	v = dict(f)
	v["transfers"] = TRANSFER_PURPOSES
	if f.warehouse:
		v["warehouses"] = tree_values("Warehouse", f.warehouse)
	if f.item_group:
		v["item_groups"] = tree_values("Item Group", f.item_group)
	return v


def _sle_where(f):
	"""Ledger conditions. Transfers are excluded by voucher via one subquery rather than
	a join on every row: company-wide all transfers are left out; with a Warehouse
	filter only transfers that stay inside the selected warehouses are left out."""
	inside = ""
	if f.warehouse:
		inside = """AND EXISTS (
			SELECT 1 FROM `tabStock Entry Detail` sed
			WHERE sed.parent = se.name
				AND sed.s_warehouse IN %(warehouses)s
				AND sed.t_warehouse IN %(warehouses)s)"""
	excluded = f"""
		SELECT se.name FROM `tabStock Entry` se
		WHERE se.docstatus = 1 AND se.company = %(company)s AND se.purpose IN %(transfers)s
			AND se.posting_date BETWEEN %(from_date)s AND %(to_date)s {inside}"""

	cond = [
		"sle.is_cancelled = 0",
		"sle.company = %(company)s",
		"sle.posting_date BETWEEN %(from_date)s AND %(to_date)s",
		"sle.voucher_type != 'Stock Reconciliation'",
		f"NOT (sle.voucher_type = 'Stock Entry' AND sle.voucher_no IN ({excluded}))",
	]
	if f.warehouse:
		cond.append("sle.warehouse IN %(warehouses)s")
	if f.item_group:
		cond.append("i.item_group IN %(item_groups)s")
	return " AND ".join(cond)


def _sle_from(f):
	join_item = "INNER JOIN `tabItem` i ON i.name = sle.item_code" if f.item_group else ""
	return f"`tabStock Ledger Entry` sle {join_item}"


def _bin_where(f):
	cond = ["w.company = %(company)s"]
	if f.warehouse:
		cond.append("b.warehouse IN %(warehouses)s")
	if f.item_group:
		cond.append("i.item_group IN %(item_groups)s")
	return " AND ".join(cond)


BIN_FROM = """`tabBin` b
	INNER JOIN `tabWarehouse` w ON w.name = b.warehouse
	INNER JOIN `tabItem` i ON i.name = b.item_code"""


# ---------- movement ----------


def movement_by_date(f):
	return frappe.db.sql(
		f"""
		SELECT
			sle.posting_date,
			SUM(CASE WHEN sle.actual_qty > 0 THEN sle.stock_value_difference ELSE 0 END) AS in_value,
			SUM(CASE WHEN sle.actual_qty < 0 THEN -sle.stock_value_difference ELSE 0 END) AS out_value
		FROM {_sle_from(f)}
		WHERE {_sle_where(f)}
		GROUP BY sle.posting_date
		""",
		_values(f),
		as_dict=True,
	)


def movement_totals(f):
	return frappe.db.sql(
		f"""
		SELECT
			SUM(CASE WHEN sle.actual_qty > 0 THEN sle.stock_value_difference ELSE 0 END) AS in_value,
			SUM(CASE WHEN sle.actual_qty < 0 THEN -sle.stock_value_difference ELSE 0 END) AS out_value
		FROM {_sle_from(f)}
		WHERE {_sle_where(f)}
		""",
		_values(f),
		as_dict=True,
	)[0]


def _trend(daily, transfers_daily, from_date, to_date, grain):
	rows = [frappe._dict(d=r.posting_date, i=r.in_value, o=r.out_value, t=0) for r in daily]
	rows += [frappe._dict(d=r.posting_date, i=0, o=0, t=r.amount) for r in transfers_daily]
	return fold_trend(rows, "d", {"stock_in": "i", "stock_out": "o", "transfers": "t"}, from_date, to_date, grain)


SALES_DOCS = "('Delivery Note', 'Sales Invoice')"
PURCHASE_DOCS = "('Purchase Receipt', 'Purchase Invoice')"
MOVE_KINDS = {
	# kind: condition on the ledger row
	"issued": f"sle.actual_qty < 0 AND sle.voucher_type NOT IN {PURCHASE_DOCS}",
	"received": f"sle.actual_qty > 0 AND sle.voucher_type NOT IN {SALES_DOCS}",
	"customer_returns": f"sle.actual_qty > 0 AND sle.voucher_type IN {SALES_DOCS}",
	"supplier_returns": f"sle.actual_qty < 0 AND sle.voucher_type IN {PURCHASE_DOCS}",
}


def movement_rollup(f, top=TOP_N):
	"""One grouped ledger scan -> top items issued, received, returned by customers and
	returned to suppliers (by stock qty)."""
	cols = []
	for kind, cond in MOVE_KINDS.items():
		cols.append(f"ABS(SUM(CASE WHEN {cond} THEN sle.actual_qty ELSE 0 END)) AS {kind}_qty")
		cols.append(f"ABS(SUM(CASE WHEN {cond} THEN sle.stock_value_difference ELSE 0 END)) AS {kind}_amount")
		cols.append(f"COUNT(DISTINCT CASE WHEN {cond} THEN sle.voucher_no END) AS {kind}_docs")

	rows = frappe.db.sql(
		f"""
		SELECT sle.item_code, {", ".join(cols)}
		FROM {_sle_from(f)}
		WHERE {_sle_where(f)}
		GROUP BY sle.item_code
		""",
		_values(f),
		as_dict=True,
	)

	out = {}
	for kind in MOVE_KINDS:
		ranked = sorted((r for r in rows if flt(r[f"{kind}_qty"]) > 0), key=lambda r: flt(r[f"{kind}_qty"]), reverse=True)[:top]
		out[kind] = [
			frappe._dict(item_code=r.item_code, qty=r[f"{kind}_qty"], amount=r[f"{kind}_amount"], docs=r[f"{kind}_docs"])
			for r in ranked
		]
	_with_item_names([r for lst in out.values() for r in lst])
	return out


def _with_item_names(rows):
	if not rows:
		return rows
	items = {
		i.name: i
		for i in frappe.get_all("Item", filters={"name": ["in", list({r.item_code for r in rows})]},
			fields=["name", "item_name", "stock_uom"])
	}
	for r in rows:
		it = items.get(r.item_code) or {}
		r.item_name = it.get("item_name") or r.item_code
		r.uom = it.get("stock_uom")
	return rows


# ---------- transfers between warehouses ----------


def _transfer_where(f):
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
	return " AND ".join(cond)


def _transfer_from(f):
	join_item = "INNER JOIN `tabItem` i ON i.name = sed.item_code" if f.item_group else ""
	return f"""`tabStock Entry Detail` sed
		INNER JOIN `tabStock Entry` se ON se.name = sed.parent
		{join_item}"""


def transfers_by_date(f):
	return frappe.db.sql(
		f"""
		SELECT se.posting_date, SUM(sed.amount) AS amount, COUNT(DISTINCT se.name) AS entries
		FROM {_transfer_from(f)}
		WHERE {_transfer_where(f)}
		GROUP BY se.posting_date
		""",
		_values(f),
		as_dict=True,
	)


def transfers_total(f):
	return flt(frappe.db.sql(
		f"SELECT SUM(sed.amount) FROM {_transfer_from(f)} WHERE {_transfer_where(f)}", _values(f)
	)[0][0])


def transfer_routes(f, top=TOP_N):
	return frappe.db.sql(
		f"""
		SELECT sed.s_warehouse AS `from`, sed.t_warehouse AS `to`, SUM(sed.amount) AS amount,
			COUNT(DISTINCT se.name) AS entries, COUNT(DISTINCT sed.item_code) AS items
		FROM {_transfer_from(f)}
		WHERE {_transfer_where(f)}
		GROUP BY sed.s_warehouse, sed.t_warehouse
		ORDER BY amount DESC
		LIMIT {int(top)}
		""",
		_values(f),
		as_dict=True,
	)


def transfer_items(f, top=TOP_N):
	rows = frappe.db.sql(
		f"""
		SELECT sed.item_code, SUM(sed.transfer_qty) AS qty, SUM(sed.amount) AS amount, COUNT(DISTINCT se.name) AS docs
		FROM {_transfer_from(f)}
		WHERE {_transfer_where(f)}
		GROUP BY sed.item_code
		ORDER BY qty DESC
		LIMIT {int(top)}
		""",
		_values(f),
		as_dict=True,
	)
	return _with_item_names(rows)


def transfer_recent(f, top=TOP_N):
	return frappe.db.sql(
		f"""
		SELECT se.name AS entry, se.posting_date, se.owner,
			GROUP_CONCAT(DISTINCT sed.s_warehouse SEPARATOR ', ') AS `from`,
			GROUP_CONCAT(DISTINCT sed.t_warehouse SEPARATOR ', ') AS `to`,
			COUNT(*) AS `lines`, SUM(sed.amount) AS amount
		FROM {_transfer_from(f)}
		WHERE {_transfer_where(f)}
		GROUP BY se.name, se.posting_date, se.owner
		ORDER BY se.posting_date DESC, se.name DESC
		LIMIT {int(top)}
		""",
		_values(f),
		as_dict=True,
	)


# ---------- current position ----------


def _per_item_bin(f):
	return f"""
		SELECT b.item_code, SUM(b.actual_qty) AS qty, SUM(b.stock_value) AS stock_value,
			COUNT(DISTINCT CASE WHEN b.actual_qty != 0 THEN b.warehouse END) AS warehouses
		FROM {BIN_FROM}
		WHERE {_bin_where(f)}
		GROUP BY b.item_code
	"""


def position(f):
	row = frappe.db.sql(
		f"""
		SELECT SUM(t.stock_value) AS stock_value,
			SUM(CASE WHEN t.qty > 0 THEN 1 ELSE 0 END) AS skus,
			SUM(CASE WHEN t.qty < 0 THEN 1 ELSE 0 END) AS negative
		FROM ({_per_item_bin(f)}) t
		""",
		_values(f),
		as_dict=True,
	)[0]
	row.warehouses = frappe.db.sql(
		f"SELECT COUNT(DISTINCT b.warehouse) FROM {BIN_FROM} WHERE {_bin_where(f)} AND b.actual_qty != 0",
		_values(f),
	)[0][0]
	return row


def top_value(f, top=TOP_N):
	rows = frappe.db.sql(
		f"""
		SELECT t.item_code, t.qty AS actual_qty, t.stock_value, t.warehouses
		FROM ({_per_item_bin(f)}) t
		WHERE t.stock_value > 0
		ORDER BY t.stock_value DESC
		LIMIT {int(top)}
		""",
		_values(f),
		as_dict=True,
	)
	return _with_item_names(rows)


def by_item_group(f):
	return frappe.db.sql(
		f"""
		SELECT i.item_group AS label, SUM(b.stock_value) AS value
		FROM {BIN_FROM}
		WHERE {_bin_where(f)}
		GROUP BY i.item_group
		HAVING SUM(b.stock_value) > 0
		""",
		_values(f),
		as_dict=True,
	)


def by_warehouse(f, top=TOP_N):
	return frappe.db.sql(
		f"""
		SELECT b.warehouse, MAX(w.warehouse_name) AS warehouse_name, SUM(b.stock_value) AS stock_value,
			SUM(CASE WHEN b.actual_qty > 0 THEN 1 ELSE 0 END) AS skus
		FROM {BIN_FROM}
		WHERE {_bin_where(f)}
		GROUP BY b.warehouse
		HAVING SUM(b.stock_value) != 0
		ORDER BY stock_value DESC
		LIMIT {int(top)}
		""",
		_values(f),
		as_dict=True,
	)


def slow_movers(f, top=TOP_N):
	"""Items holding stock now with no outward movement in the selected dates.
	Totals and the top rows come from one query via window functions."""
	rows = frappe.db.sql(
		f"""
		SELECT t.item_code, t.qty AS actual_qty, t.stock_value,
			SUM(t.stock_value) OVER () AS total_value,
			COUNT(*) OVER () AS total_count
		FROM ({_per_item_bin(f)}) t
		LEFT JOIN (
			SELECT DISTINCT sle.item_code
			FROM {_sle_from(f)}
			WHERE {_sle_where(f)} AND sle.actual_qty < 0
		) moved ON moved.item_code = t.item_code
		WHERE t.qty > 0 AND moved.item_code IS NULL
		ORDER BY t.stock_value DESC
		LIMIT {int(top)}
		""",
		_values(f),
		as_dict=True,
	)
	result = {
		"value": flt(rows[0].total_value) if rows else 0,
		"count": rows[0].total_count if rows else 0,
		"rows": _with_item_names(rows),
	}
	if rows:
		last_out = dict(
			frappe.db.sql(
				"""
				SELECT item_code, MAX(posting_date) FROM `tabStock Ledger Entry`
				WHERE is_cancelled = 0 AND company = %(company)s AND actual_qty < 0 AND item_code IN %(items)s
				GROUP BY item_code
				""",
				{"company": f.company, "items": tuple(r.item_code for r in rows)},
			)
		)
		groups = dict(frappe.get_all("Item", filters={"name": ["in", [r.item_code for r in rows]]},
			fields=["name", "item_group"], as_list=True))
		for r in rows:
			r.last_out = last_out.get(r.item_code)
			r.item_group = groups.get(r.item_code)
	return result


def reorder_alerts(f, top=TOP_N * 2):
	"""Warehouse/item pairs whose projected qty has fallen to or below the Item Reorder level."""
	rows = frappe.db.sql(
		f"""
		SELECT
			ir.parent AS item_code,
			i.item_name,
			i.stock_uom AS uom,
			ir.warehouse,
			ir.warehouse_reorder_level AS reorder_level,
			ir.warehouse_reorder_qty AS reorder_qty,
			COALESCE(b.actual_qty, 0) AS actual_qty,
			COALESCE(b.projected_qty, 0) AS projected_qty,
			ir.warehouse_reorder_level - COALESCE(b.projected_qty, 0) AS shortfall,
			COUNT(*) OVER () AS total_count,
			SUM(CASE WHEN COALESCE(b.projected_qty, 0) <= 0 THEN 1 ELSE 0 END) OVER () AS out_count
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
		LIMIT {int(top)}
		""",
		_values(f),
		as_dict=True,
	)
	return {
		"rows": rows,
		"count": rows[0].total_count if rows else 0,
		"out_of_stock": int(flt(rows[0].out_count)) if rows else 0,
	}

