# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Data source for the Admin Dashboard page: petty cash and the other accounts listed in
# Aqiq Dashboard Settings.
#
# Who sees which account (resolved per user, before the cache):
#   - Executive Dashboard / System Manager: every account in the settings;
#   - a user with rows of their own in the settings: only those accounts;
#   - anyone else with the Admin Dashboard role: the rows that name no user.
# Balances come from the GL in each account's own currency; totals across accounts are in
# company currency as booked.

import frappe
from frappe import _
from frappe.utils import add_days, date_diff, flt, getdate

from aqiq_dashboards.api.utils import (
	EXECUTIVE_ROLE,
	TOP_N,
	bucket,
	cached,
	check_access,
	company_currency,
	parse_range,
	previous_range,
	split_other,
	trend_grain,
	trend_scope,
)

SETTINGS = "Aqiq Dashboard Settings"
RECENT_ROWS = 50
MAX_SCAN_ROWS = 5000
STALE_TOPUP_DAYS = 30


@frappe.whitelist()
def get_dashboard_data(company, from_date, to_date, period="Monthly", account=None, refresh=0, **kwargs):
	check_access("GL Entry", company, dashboard="admin")
	from_date, to_date, period = parse_range(from_date, to_date, period)
	settings = visible_accounts(company)
	if account:
		if account not in settings:
			frappe.throw(_("Account {0} is not set up for you on the Admin Dashboard").format(frappe.bold(account)), frappe.PermissionError)
		settings = {account: settings[account]}

	f = frappe._dict(company=company, from_date=from_date, to_date=to_date, accounts=tuple(sorted(settings)))
	if not settings:
		return {"configured": False, "currency": company_currency(company), "can_configure": can_configure()}
	# the account list is part of the key: users with different access never share a payload
	return cached("admin", dict(f, period=period), lambda: build(f, period, settings), refresh)


def can_configure():
	return bool(frappe.has_permission(SETTINGS, "write"))


def visible_accounts(company):
	"""{account: settings row} for the session user, limited to the selected company."""
	rows = frappe.get_all(
		"Aqiq Dashboard Account",
		filters={"parent": SETTINGS, "parenttype": SETTINGS, "parentfield": "petty_cash_accounts"},
		fields=["account", "user", "float_amount", "alert_below"],
		order_by="idx",
	)
	roles = set(frappe.get_roles())
	if roles & {EXECUTIVE_ROLE, "System Manager"}:
		chosen = rows
	else:
		own = [r for r in rows if r.user == frappe.session.user]
		chosen = own or [r for r in rows if not r.user]

	if not chosen:
		return {}
	in_company = set(
		frappe.get_all(
			"Account", filters={"name": ("in", list({r.account for r in chosen})), "company": company}, pluck="name"
		)
	)
	out = {}
	for r in chosen:
		if r.account in in_company and r.account not in out:
			out[r.account] = r
	return out


# ---------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------
def build(f, period, settings):
	prev_from, prev_to = previous_range(f.from_date, f.to_date, period)
	tf = trend_scope(f, period)
	accounts = account_rows(f, settings)
	movements = period_movements(f)
	prev = period_movements(frappe._dict(f, from_date=prev_from, to_date=prev_to))
	entries = ledger(f)
	heads = spend_by_head(f)

	k = kpis(f, accounts, movements, prev, entries)
	return {
		"configured": True,
		"currency": company_currency(f.company),
		"kpis": k,
		"accounts": accounts,
		"trend": balance_trend(tf, accounts, trend_grain(period, tf.from_date, tf.to_date)),
		"spend_heads": split_other(heads, keep=8),
		"spend_top": heads[:TOP_N],
		"transactions": list(reversed(entries))[:RECENT_ROWS],
		"topups": [e for e in reversed(entries) if flt(e.debit) > 0][:TOP_N],
		"attention": attention(f, accounts, k),
		"can_configure": can_configure(),
	}


def gl_where(f, alias="g"):
	return f"""{alias}.company = %(company)s AND {alias}.is_cancelled = 0 AND {alias}.account IN %(accounts)s"""


def not_internal(alias="g"):
	"""Excludes the side of a transfer between two tracked accounts (nothing enters or leaves
	petty cash as a whole)."""
	return f"""NOT EXISTS (
		SELECT 1 FROM `tabGL Entry` t
		WHERE t.voucher_type = {alias}.voucher_type AND t.voucher_no = {alias}.voucher_no
			AND t.is_cancelled = 0 AND t.account IN %(accounts)s AND t.account != {alias}.account
			AND (({alias}.credit > 0 AND t.debit > 0) OR ({alias}.debit > 0 AND t.credit > 0)))"""


def account_rows(f, settings):
	"""Per account: opening, money in, money out and closing, in the account's own currency,
	plus the closing balance in company currency."""
	rows = frappe.db.sql(
		"""
		SELECT acc.name AS account, acc.account_name, acc.account_currency,
			SUM(CASE WHEN g.posting_date < %(from_date)s
				THEN g.debit_in_account_currency - g.credit_in_account_currency ELSE 0 END) AS opening,
			SUM(CASE WHEN g.posting_date >= %(from_date)s THEN g.debit_in_account_currency ELSE 0 END) AS money_in,
			SUM(CASE WHEN g.posting_date >= %(from_date)s THEN g.credit_in_account_currency ELSE 0 END) AS money_out,
			SUM(g.debit_in_account_currency - g.credit_in_account_currency) AS balance,
			SUM(g.debit - g.credit) AS base_balance,
			MAX(CASE WHEN g.debit > 0 THEN g.posting_date END) AS last_topup
		FROM `tabAccount` acc
		LEFT JOIN `tabGL Entry` g
			ON g.account = acc.name AND g.is_cancelled = 0 AND g.posting_date <= %(to_date)s
		WHERE acc.name IN %(accounts)s
		GROUP BY acc.name, acc.account_name, acc.account_currency
		""",
		f,
		as_dict=True,
	)
	default = company_currency(f.company)
	order = {a: i for i, a in enumerate(settings)}
	for r in rows:
		s = settings[r.account]
		r.account_currency = r.account_currency or default
		for key in ("opening", "money_in", "money_out", "balance", "base_balance"):
			r[key] = flt(r[key], 2)
		r.float_amount = flt(s.float_amount, 2)
		r.alert_below = flt(s.alert_below, 2)
		r.user = s.user
		r.used_pct = (r.float_amount - r.balance) / r.float_amount * 100 if r.float_amount else None
		r.topup_needed = flt(max(r.float_amount - r.balance, 0), 2) if r.float_amount else None
		r.low = bool(r.alert_below and r.balance < r.alert_below)
	rows.sort(key=lambda r: order.get(r.account, 0))
	return rows


def period_movements(f):
	"""Company-currency money in / out of the accounts in a period, with entry counts.
	Transfers between two of the tracked accounts move nothing in or out of petty cash as a
	whole, so they are left out here (each account's own row still shows them)."""
	row = frappe.db.sql(
		f"""
		SELECT SUM(g.debit) AS money_in, SUM(g.credit) AS money_out,
			SUM(CASE WHEN g.credit > 0 THEN 1 ELSE 0 END) AS spends,
			SUM(CASE WHEN g.debit > 0 THEN 1 ELSE 0 END) AS topups,
			MAX(g.credit) AS largest
		FROM `tabGL Entry` g
		WHERE {gl_where(f)} AND g.posting_date BETWEEN %(from_date)s AND %(to_date)s AND {not_internal()}
		""",
		f,
		as_dict=True,
	)[0]
	return frappe._dict({k: flt(v, 2) for k, v in row.items()})


def ledger(f):
	"""Every entry on the accounts in the period, oldest first, with a running balance per account."""
	opening = {
		r.account: flt(r.balance)
		for r in frappe.db.sql(
			f"""
			SELECT g.account, SUM(g.debit_in_account_currency - g.credit_in_account_currency) AS balance
			FROM `tabGL Entry` g WHERE {gl_where(f)} AND g.posting_date < %(from_date)s
			GROUP BY g.account
			""",
			f,
			as_dict=True,
		)
	}
	rows = frappe.db.sql(
		f"""
		SELECT g.posting_date, g.account, g.voucher_type, g.voucher_no, g.against, g.party, g.remarks,
			g.debit_in_account_currency AS debit, g.credit_in_account_currency AS credit,
			g.debit AS base_debit, g.credit AS base_credit, g.account_currency, g.creation
		FROM `tabGL Entry` g
		WHERE {gl_where(f)} AND g.posting_date BETWEEN %(from_date)s AND %(to_date)s
		ORDER BY g.posting_date, g.creation
		LIMIT {MAX_SCAN_ROWS}
		""",
		f,
		as_dict=True,
	)
	sides = {}
	for r in rows:
		sides.setdefault((r.voucher_type, r.voucher_no), set()).add("in" if flt(r.debit) else "out")
	running = dict(opening)
	for r in rows:
		r.internal = sides[(r.voucher_type, r.voucher_no)] == {"in", "out"}
		running[r.account] = flt(running.get(r.account, 0) + flt(r.debit) - flt(r.credit), 2)
		r.balance = running[r.account]
		r.remarks = clean_remarks(r.remarks)
	return rows


def clean_remarks(text):
	text = (text or "").strip()
	if text.lower() in ("no remarks", "none"):
		return ""
	return text[:140]


def spend_by_head(f):
	"""Where the money went: the other side of every entry that paid out of the accounts."""
	return frappe.db.sql(
		f"""
		SELECT IFNULL(acc.account_name, o.account) AS label, o.account, SUM(o.debit - o.credit) AS value
		FROM `tabGL Entry` o
		LEFT JOIN `tabAccount` acc ON acc.name = o.account
		WHERE o.company = %(company)s AND o.is_cancelled = 0
			AND o.account NOT IN %(accounts)s
			AND o.debit > 0
			AND (o.voucher_type, o.voucher_no) IN (
				SELECT g.voucher_type, g.voucher_no FROM `tabGL Entry` g
				WHERE {gl_where(f)} AND g.credit > 0
					AND g.posting_date BETWEEN %(from_date)s AND %(to_date)s)
		GROUP BY o.account, acc.account_name
		HAVING value > 0
		ORDER BY value DESC
		""",
		f,
		as_dict=True,
	)


def balance_trend(tf, accounts, grain):
	"""Closing balance per account at the end of each bucket, plus money in / out per bucket."""
	daily = frappe.db.sql(
		f"""
		SELECT g.posting_date AS d, g.account,
			SUM(g.debit_in_account_currency) AS money_in, SUM(g.credit_in_account_currency) AS money_out,
			SUM(CASE WHEN {not_internal()} THEN g.debit ELSE 0 END) AS base_in,
			SUM(CASE WHEN {not_internal()} THEN g.credit ELSE 0 END) AS base_out
		FROM `tabGL Entry` g
		WHERE {gl_where(tf)} AND g.posting_date BETWEEN %(from_date)s AND %(to_date)s
		GROUP BY g.posting_date, g.account
		""",
		tf,
		as_dict=True,
	)
	opening = {
		r.account: flt(r.balance)
		for r in frappe.db.sql(
			f"""
			SELECT g.account, SUM(g.debit_in_account_currency - g.credit_in_account_currency) AS balance
			FROM `tabGL Entry` g WHERE {gl_where(tf)} AND g.posting_date < %(from_date)s GROUP BY g.account
			""",
			tf,
			as_dict=True,
		)
	}
	by_day = {}
	for r in daily:
		by_day.setdefault(str(getdate(r.d)), []).append(r)

	keys, labels = [], []
	running = {a.account: opening.get(a.account, 0.0) for a in accounts}
	series = {a.account: [] for a in accounts}
	money_in, money_out = [], []
	d, end = getdate(tf.from_date), getdate(tf.to_date)
	while d <= end:
		key, label = bucket(d, grain)
		if not keys or keys[-1] != key:
			keys.append(key)
			labels.append(label)
			for a in series:
				series[a].append(0.0)
			money_in.append(0.0)
			money_out.append(0.0)
		for r in by_day.get(str(d), []):
			running[r.account] = running.get(r.account, 0.0) + flt(r.money_in) - flt(r.money_out)
			money_in[-1] += flt(r.base_in)
			money_out[-1] += flt(r.base_out)
		for a in series:
			series[a][-1] = flt(running[a], 2)
		d = add_days(d, 1)

	names = {a.account: a.account_name for a in accounts}
	return {
		"labels": labels,
		"grain": grain,
		"series": [{"account": a, "label": names[a], "data": v} for a, v in series.items()],
		"money_in": [flt(v, 2) for v in money_in],
		"money_out": [flt(v, 2) for v in money_out],
	}


# ---------------------------------------------------------------------------
# KPIs and attention
# ---------------------------------------------------------------------------
def kpis(f, accounts, m, p, entries):
	days = max(date_diff(f.to_date, f.from_date) + 1, 1)
	floats = [a for a in accounts if a.float_amount]
	float_total = sum(a.float_amount for a in floats)
	float_left = sum(a.balance for a in floats)
	last_topup = max((getdate(a.last_topup) for a in accounts if a.last_topup), default=None)
	currencies = {}
	for a in accounts:
		c = currencies.setdefault(a.account_currency, {"currency": a.account_currency, "balance": 0.0, "is_company_currency": a.account_currency == company_currency(f.company)})
		c["balance"] = flt(c["balance"] + a.balance, 2)
	return {
		"balance": flt(sum(a.base_balance for a in accounts), 2),
		"currencies": sorted(currencies.values(), key=lambda c: (not c["is_company_currency"], c["currency"])),
		"spent": m.money_out,
		"spent_prev": p.money_out,
		"topped_up": m.money_in,
		"topped_up_prev": p.money_in,
		"spends": int(m.spends or 0),
		"spends_prev": int(p.spends or 0),
		"topups": int(m.topups or 0),
		"largest": m.largest,
		"avg_daily_spend": flt(m.money_out / days, 2),
		"float_used_pct": (float_total - float_left) / float_total * 100 if float_total else None,
		"days_since_topup": date_diff(f.to_date, last_topup) if last_topup else None,
		"low_accounts": sum(1 for a in accounts if a.low),
		"accounts": len(accounts),
		"truncated": len(entries) >= MAX_SCAN_ROWS,
	}


def attention(f, accounts, k):
	items = []

	def add(level, title, detail, route=None):
		items.append({"level": level, "title": title, "detail": detail, "route": route})

	for a in accounts:
		if a.balance < 0:
			add("danger", _("{0} is overdrawn").format(a.account_name),
				_("Balance {0}: entries exceed what was topped up").format(frappe.format(a.balance, {"fieldtype": "Currency", "options": a.account_currency})))
		elif a.low:
			add("warning", _("{0} is below its alert level").format(a.account_name),
				_("Top up about {0} to restore the float").format(frappe.format(a.topup_needed or 0, {"fieldtype": "Currency", "options": a.account_currency}))
				if a.topup_needed else _("Balance has fallen below {0}").format(a.alert_below))
		elif a.used_pct is not None and a.used_pct >= 80:
			add("warning", _("{0}: {1}% of the float spent").format(a.account_name, round(a.used_pct)),
				_("Plan a top-up of about {0}").format(frappe.format(a.topup_needed or 0, {"fieldtype": "Currency", "options": a.account_currency})))
		if a.last_topup and a.money_out and date_diff(f.to_date, a.last_topup) > STALE_TOPUP_DAYS:
			add("info", _("{0}: no top-up for {1} days").format(a.account_name, date_diff(f.to_date, a.last_topup)),
				_("Still spending; check the float is reconciled"))

	if k["truncated"]:
		add("info", _("Showing the first {0} entries").format(MAX_SCAN_ROWS), _("Pick a shorter period for the full list"))
	if not items:
		add("good", _("Petty cash is in order"), _("No account is overdrawn or below its alert level"))

	order = {"danger": 0, "warning": 1, "info": 2, "good": 3}
	items.sort(key=lambda i: order[i["level"]])
	return items
