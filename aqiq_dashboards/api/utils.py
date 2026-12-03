# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Helpers shared by every dashboard API.
#
# Performance rules the dashboards follow:
#   - aggregate in SQL (GROUP BY / LIMIT); never pull document lines into Python
#   - trends are grouped by date in SQL, then folded into period buckets
#   - each dashboard payload is cached per filter set for CACHE_TTL seconds;
#     the Refresh button passes refresh=1 to rebuild it

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, date_diff, flt, getdate
from frappe.utils.nestedset import get_descendants_of

PERIODS = ("Daily", "Weekly", "Monthly", "Quarterly", "Annually", "Custom")
TREND_DAYS_FOR_DAILY = 14
TOP_N = 10
CACHE_TTL = 300  # seconds


# One role per dashboard; Executive Dashboard opens every dashboard.
EXECUTIVE_ROLE = "Executive Dashboard"
DASHBOARD_ROLES = {
	"executive": EXECUTIVE_ROLE,
	"sales": "Sales Dashboard",
	"procurement": "Procurement Dashboard",
	"stock": "Stock Dashboard",
	"accounting": "Accounts Dashboard",
	"admin": "Admin Dashboard",
}


def dashboard_roles(name):
	return sorted({DASHBOARD_ROLES[name], EXECUTIVE_ROLE, "System Manager"})


def require_dashboard(name):
	frappe.only_for(dashboard_roles(name))


def allowed_values(link_doctype, for_doctype):
	"""Values of `link_doctype` the session user is limited to by User Permissions when
	reading `for_doctype`, or None when unrestricted (tree descendants are included)."""
	from frappe.core.doctype.user_permission.user_permission import get_user_permissions

	rows = get_user_permissions(frappe.session.user).get(link_doctype) or []
	values = [r.doc for r in rows if not r.applicable_for or r.applicable_for == for_doctype]
	return values or None


def check_access(doctype, company=None, dashboard=None, **links):
	"""Access plus User Permissions on Company and on each filter in `links` (filter name ->
	(link doctype, value)). A dashboard is opened by its dashboard role (or Executive Dashboard);
	anything else (the Procurement Register report) needs read access to `doctype`. Returns the
	filter values to use: a restricted user's blank filter becomes their single allowed value,
	or they must pick one."""
	if dashboard:
		require_dashboard(dashboard)
	elif not frappe.has_permission(doctype, "read"):
		frappe.throw(_("Not permitted to view {0} data").format(_(doctype)), frappe.PermissionError)

	if not company:
		frappe.throw(_("Company is required"))
	companies = allowed_values("Company", doctype)
	if companies and company not in companies:
		frappe.throw(_("Not permitted to view data for company {0}").format(company), frappe.PermissionError)

	resolved = {}
	for key, (link_doctype, value) in links.items():
		allowed = allowed_values(link_doctype, doctype)
		if allowed:
			if value and value not in allowed:
				frappe.throw(_("Not permitted to view data for {0} {1}").format(_(link_doctype), value), frappe.PermissionError)
			if not value:
				if len(allowed) > 1:
					frappe.throw(_("Select a {0}: your access is limited to specific ones").format(_(link_doctype)))
				value = allowed[0]
		resolved[key] = value or None
	return frappe._dict(resolved)


def check_unrestricted(*pairs):
	"""Company-wide dashboards list every party and warehouse, so users limited to specific
	ones by User Permissions may not open them. `pairs` are (link doctype, for doctype)."""
	for link_doctype, for_doctype in pairs:
		if allowed_values(link_doctype, for_doctype):
			frappe.throw(
				_("This dashboard covers the whole company and your access is limited to specific {0} records").format(_(link_doctype)),
				frappe.PermissionError,
			)


def cached(name, filters, builder, refresh=False):
	"""Return builder() from the Redis cache, keyed by dashboard name and filters."""
	payload = json.dumps({k: str(v) for k, v in sorted(filters.items()) if v not in (None, "")}, sort_keys=True)
	key = f"aqiq_dashboards:{name}:{frappe.local.site}:{hashlib.md5(payload.encode()).hexdigest()}"
	cache = frappe.cache()

	if not cint(refresh):
		hit = cache.get_value(key)
		if hit is not None:
			return hit

	data = builder()
	cache.set_value(key, data, expires_in_sec=CACHE_TTL)
	return data


def parse_range(from_date, to_date, period):
	from_date, to_date = getdate(from_date), getdate(to_date)
	if from_date > to_date:
		frappe.throw(_("From Date cannot be after To Date"))
	if period not in PERIODS:
		period = "Custom"
	return from_date, to_date, period


def previous_range(from_date, to_date, period="Custom"):
	"""The comparison window: yesterday, the same days last week / month / quarter / year,
	or for a custom range the same number of days immediately before it."""
	shift = {"Daily": None, "Weekly": None, "Monthly": -1, "Quarterly": -3, "Annually": -12}.get(period, "custom")
	if period == "Daily":
		return add_days(from_date, -1), add_days(to_date, -1)
	if period == "Weekly":
		return add_days(from_date, -7), add_days(to_date, -7)
	if shift == "custom":
		span = date_diff(to_date, from_date) + 1
		return add_days(from_date, -span), add_days(from_date, -1)
	return getdate(add_months(from_date, shift)), getdate(add_months(to_date, shift))


def trend_grain(period, from_date, to_date):
	"""Charts break the selected period down one level finer."""
	if period in ("Daily", "Weekly", "Monthly"):
		return "Daily"
	if period == "Quarterly":
		return "Weekly"
	if period == "Annually":
		return "Monthly"
	span = date_diff(to_date, from_date) + 1
	return "Daily" if span <= 45 else "Weekly" if span <= 190 else "Monthly" if span <= 1100 else "Annually"


def trend_scope(f, period):
	"""Dates the trend charts cover. A single day has nothing to trend, so Daily shows the
	last TREND_DAYS_FOR_DAILY days up to the selected day; every other period uses the range."""
	if period == "Daily":
		return frappe._dict(f, from_date=add_days(f.to_date, -(TREND_DAYS_FOR_DAILY - 1)))
	return f


def tree_values(doctype, name):
	"""The node plus all its descendants, for IN filters on tree doctypes."""
	return tuple([name] + get_descendants_of(doctype, name))


def company_currency(company):
	return frappe.get_cached_value("Company", company, "default_currency")


def bucket(d, grain):
	d = getdate(d)
	if grain == "Daily":
		return d.strftime("%Y-%m-%d"), d.strftime("%d %b")
	if grain == "Weekly":
		start = add_days(d, -d.weekday())
		return start.strftime("%Y-%m-%d"), start.strftime("%d %b")
	if grain == "Monthly":
		return d.strftime("%Y-%m"), d.strftime("%b %Y")
	if grain == "Quarterly":
		q = (d.month - 1) // 3 + 1
		return f"{d.year}-Q{q}", f"Q{q} {d.year}"
	return str(d.year), str(d.year)


def fold_trend(rows, date_field, series, from_date, to_date, grain):
	"""Fold per-date SQL rows into buckets of `grain`; every bucket in range is present so
	gaps chart as zero. `series` maps output series name -> row field."""
	buckets = {}
	d = from_date
	while d <= to_date:
		key, label = bucket(d, grain)
		if key not in buckets:
			buckets[key] = {"label": label, **{s: 0.0 for s in series}}
		d = add_days(d, 1)

	for r in rows:
		b = buckets.get(bucket(r[date_field], grain)[0])
		if b:
			for s, field in series.items():
				b[s] += flt(r.get(field))

	ordered = [buckets[k] for k in sorted(buckets)]
	out = {"labels": [b["label"] for b in ordered], "grain": grain}
	for s in series:
		out[s] = [flt(b[s], 2) for b in ordered]
	return out


def daily_series(rows, date_field, field):
	"""{ 'YYYY-MM-DD': value } for calendar heatmaps."""
	out = {}
	for r in rows:
		k = getdate(r[date_field]).strftime("%Y-%m-%d")
		out[k] = out.get(k, 0) + flt(r.get(field))
	return out


def split_other(rows, label_field="label", value_field="value", keep=6):
	"""Sorted rows -> {labels, values}; everything past `keep` folds into Other."""
	pairs = [(r[label_field] or _("Uncategorised"), flt(r[value_field])) for r in rows]
	pairs = sorted(pairs, key=lambda d: d[1], reverse=True)
	if len(pairs) > keep + 1:
		pairs = pairs[:keep] + [(_("Other"), sum(v for _k, v in pairs[keep:]))]
	return {"labels": [k for k, _v in pairs], "values": [flt(v, 2) for _k, v in pairs]}


def pct_change(curr, prev):
	return ((flt(curr) - flt(prev)) / abs(flt(prev)) * 100) if flt(prev) else None


def rollup_items(rows, top=TOP_N):
	"""Fold (item_code, item_group, is_return) SQL rows into top items by value and qty,
	returned items, item-group totals, distinct item count and line count.
	Shared by the sales and procurement roll-ups."""
	sold, returned, groups = {}, {}, {}
	for r in rows:
		target = returned if r.is_return else sold
		a = target.setdefault(r.item_code, frappe._dict(
			item_code=r.item_code, item_name=r.item_name, uom=r.uom, qty=0, amount=0, docs=0))
		a.qty += abs(flt(r.qty))
		a.amount += abs(flt(r.amount))
		a.docs += r.docs or 0
		if not r.is_return:
			g = r.item_group or ""
			groups[g] = groups.get(g, 0) + flt(r.amount)

	sold_list = list(sold.values())
	return {
		"top_value": sorted(sold_list, key=lambda a: a.amount, reverse=True)[:top],
		"top_qty": sorted(sold_list, key=lambda a: a.qty, reverse=True)[:top],
		"returned": sorted(returned.values(), key=lambda a: a.amount, reverse=True)[:top],
		"groups": [{"label": g, "value": v} for g, v in groups.items()],
		"count": len(sold),
		"lines": sum(r.line_count or 0 for r in rows),
	}
