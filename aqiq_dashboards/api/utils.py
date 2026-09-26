# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Helpers shared by every dashboard API.

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, flt, getdate
from frappe.utils.nestedset import get_descendants_of

PERIODS = ("Daily", "Monthly", "Quarterly", "Annually")
TOP_N = 10


def check_access(doctype):
	if not frappe.has_permission(doctype, "read"):
		frappe.throw(_("Not permitted to view {0} data").format(_(doctype)), frappe.PermissionError)


def parse_range(from_date, to_date, period):
	from_date, to_date = getdate(from_date), getdate(to_date)
	if from_date > to_date:
		frappe.throw(_("From Date cannot be after To Date"))
	if period not in PERIODS:
		period = "Monthly"
	return from_date, to_date, period


def previous_range(from_date, to_date):
	"""Same-length window immediately before the selected one."""
	span = date_diff(to_date, from_date) + 1
	return add_days(from_date, -span), add_days(from_date, -1)


def tree_values(doctype, name):
	"""The node plus all its descendants, for IN filters on tree doctypes."""
	return tuple([name] + get_descendants_of(doctype, name))


def company_currency(company):
	return frappe.get_cached_value("Company", company, "default_currency")


def bucket(d, period):
	d = getdate(d)
	if period == "Daily":
		return d.strftime("%Y-%m-%d"), d.strftime("%d %b")
	if period == "Monthly":
		return d.strftime("%Y-%m"), d.strftime("%b %Y")
	if period == "Quarterly":
		q = (d.month - 1) // 3 + 1
		return f"{d.year}-Q{q}", f"Q{q} {d.year}"
	return str(d.year), str(d.year)


def empty_buckets(from_date, to_date, period, series):
	"""Every bucket in the range, each holding zeroed series, so gaps chart as zero."""
	out = {}
	d = from_date
	while d <= to_date:
		key, label = bucket(d, period)
		if key not in out:
			out[key] = {"label": label, **{s: 0 for s in series}}
		d = add_days(d, 1)
	return out


def trend_payload(buckets, series):
	ordered = [buckets[k] for k in sorted(buckets)]
	payload = {"labels": [b["label"] for b in ordered]}
	for s in series:
		payload[s] = [flt(b[s], 2) for b in ordered]
	return payload


def split_other(pairs, keep=6):
	"""Sorted (label, value) pairs; everything past `keep` folds into Other."""
	pairs = sorted(pairs, key=lambda d: d[1], reverse=True)
	if len(pairs) > keep + 1:
		pairs = pairs[:keep] + [(_("Other"), sum(v for _k, v in pairs[keep:]))]
	return {"labels": [k for k, _v in pairs], "values": [flt(v, 2) for _k, v in pairs]}


def rank_items(rows, qty_field="stock_qty", amount_field="gross_amount", doc_field="invoice", absolute=False, top=TOP_N):
	"""Aggregate line rows per item; returns two lists sorted by amount and by qty."""
	agg = {}
	for r in rows:
		a = agg.setdefault(
			r.item_code,
			{"item_code": r.item_code, "item_name": r.item_name, "uom": r.get("stock_uom") or r.get("uom"),
			 "qty": 0, "amount": 0, "docs": set()},
		)
		a["qty"] += flt(r.get(qty_field))
		a["amount"] += flt(r.get(amount_field))
		a["docs"].add(r.get(doc_field))

	items = []
	for a in agg.values():
		if absolute:
			a["qty"], a["amount"] = abs(a["qty"]), abs(a["amount"])
		a["docs"] = len(a["docs"])
		items.append(a)

	by_amount = sorted(items, key=lambda a: a["amount"], reverse=True)[:top]
	by_qty = sorted(items, key=lambda a: a["qty"], reverse=True)[:top]
	return by_amount, by_qty
