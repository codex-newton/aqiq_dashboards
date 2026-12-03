// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt

frappe.pages["admin-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Admin Dashboard"), single_column: true });
	wrapper.dashboard = new AdminDashboard(page);
};

frappe.pages["admin-dashboard"].on_page_show = function (wrapper) {
	wrapper.dashboard && wrapper.dashboard.show();
};

class AdminDashboard extends aqiq_dashboards.Dashboard {
	constructor(page) {
		super(page, {
			title: __("Petty Cash"),
			method: "aqiq_dashboards.api.admin.get_dashboard_data",
			filters: [
				{
					fieldname: "account", label: __("Account"), fieldtype: "Link", options: "Account",
					get_query: () => ({ filters: { is_group: 0, root_type: "Asset" } }),
				},
			],
		});
	}

	layout() {
		return `
			<div data-section="setup"></div>
			<div class="aqd-kpis"></div>
			<div class="aqd-grid aqd-grid-2-1">
				${this.card("trend", __("Balance Trend"), __("Closing balance per account"), { chart: true, height: 300, trend: true })}
				${this.card("attention", `${__("Needs Attention")}<span class="aqd-count" data-count="attention" hidden></span>`, __("What to look at first"))}
			</div>
			${this.card("accounts", __("Petty Cash Accounts"), __("Each account in its own currency, as at the To date"))}
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("heads", __("Where the Money Went"), __("Expense accounts paid from petty cash in the period"), { chart: true })}
				${this.card("flow", __("Spending vs Top-ups"), __("Money out and in, company currency"), { chart: true, height: 280, trend: true })}
			</div>
			${this.card("transactions", __("Recent Transactions"), __("Latest entries in the period, with the running balance"))}
			${this.card("topups", __("Top-ups"), __("Money put into petty cash in the period"))}
		`;
	}

	render() {
		const d = this.data;
		const setup = this.section("setup");
		if (!d.configured) {
			this.$root.find(".aqd-content > :not([data-section=setup])").hide();
			setup.html(`
				<div class="aqd-card aqd-setup">
					<div class="aqd-title">${__("No petty cash accounts to show")}</div>
					<div class="aqd-sub">${d.can_configure
						? __("Add the petty cash accounts, and who may see each one, in Aqiq Dashboard Settings.")
						: __("Ask your administrator to give you a petty cash account in Aqiq Dashboard Settings.")}</div>
					${d.can_configure ? `<a class="btn btn-primary btn-sm" href="/app/aqiq-dashboard-settings">${__("Open Aqiq Dashboard Settings")}</a>` : ""}
				</div>`);
			return;
		}
		setup.empty();
		this.$root.find(".aqd-content > *").show();

		const k = d.kpis;
		const pct = (v) => (v == null ? "—" : `${flt(v).toFixed(0)}%`);
		this.kpis([
			{
				label: __("Petty Cash Balance"), value: this.short(k.balance), title: this.money(k.balance),
				foot: this.currency_breakdown(k.currencies) || __("{0} accounts as at the To date", [k.accounts]),
				tone: k.balance < 0 ? "red" : "blue",
			},
			{ label: __("Spent"), value: this.short(k.spent), title: this.money(k.spent), foot: this.delta(k.spent, k.spent_prev, false), tone: "navy", spark: d.trend.money_out },
			{ label: __("Topped Up"), value: this.short(k.topped_up), title: this.money(k.topped_up), foot: __("{0} top-ups", [k.topups]), tone: "green", spark: d.trend.money_in },
			{
				label: __("Float Used"), value: pct(k.float_used_pct),
				foot: k.float_used_pct == null ? __("Set a float in the settings") : __("of the floats set"),
				tone: k.float_used_pct == null ? "blue" : k.float_used_pct >= 80 ? "red" : k.float_used_pct >= 60 ? "amber" : "green",
			},
			{ label: __("Transactions"), value: format_number(k.spends, null, 0), foot: this.delta(k.spends, k.spends_prev, false), tone: "blue" },
			{ label: __("Largest Expense"), value: this.short(k.largest), title: this.money(k.largest), foot: __("single payment in the period"), tone: "amber" },
			{ label: __("Daily Average"), value: this.short(k.avg_daily_spend), title: this.money(k.avg_daily_spend), foot: __("spent per day"), tone: "navy" },
			{
				label: __("Last Top-up"), value: k.days_since_topup == null ? "—" : __("{0}d", [k.days_since_topup]),
				foot: k.low_accounts ? `<span class="aqd-neg">${__("{0} below alert level", [k.low_accounts])}</span>` : __("days ago"),
				tone: k.low_accounts ? "red" : "green",
			},
		]);

		const palette = this.palette();
		this.combo("trend", d.trend.labels, d.trend.series.map((s, i) => ({
			label: s.label, data: s.data, type: "line", color: palette[i % palette.length],
		})), { empty_message: __("No movement in this period") });

		this.render_attention();
		this.render_accounts();

		this.hbar("heads", d.spend_top, {
			label: (r) => r.label, value: (r) => r.value, color: this.c("navy"),
			format: (v) => this.short(v), click: (r) => this.go_to("Account", r.account),
			sub: (r) => `${this.pct(r.value / (d.kpis.spent || 1) * 100)} ${__("of spending")}`,
			empty_message: __("Nothing paid from petty cash in this period"),
		});
		this.combo("flow", d.trend.labels, [
			{ label: __("Spent"), data: d.trend.money_out, color: this.c("navy") },
			{ label: __("Topped Up"), data: d.trend.money_in, color: this.c("green") },
		], { empty_message: __("No movement in this period") });

		const entry = (r) => `${this.link(r.voucher_type, r.voucher_no)}${r.internal ? ` <span class="aqd-pill blue">${__("Transfer")}</span>` : ""}<div class="aqd-small">${this.esc(__(r.voucher_type))}</div>`;
		const detail = (r) => this.esc(r.remarks || r.party || r.against || "");
		const acc_name = (r) => this.esc((d.accounts.find((a) => a.account === r.account) || {}).account_name || r.account);
		this.table("transactions", [
			{ label: __("Date"), html: (r) => this.date(r.posting_date) },
			{ label: __("Account"), clip: true, html: acc_name },
			{ label: __("Entry"), html: entry },
			{ label: __("Details"), clip: true, html: detail },
			{ label: __("In"), num: true, html: (r) => (flt(r.debit) ? `<span class="aqd-pos">${this.money_in(r.debit, r.account_currency)}</span>` : "") },
			{ label: __("Out"), num: true, html: (r) => (flt(r.credit) ? this.money_in(r.credit, r.account_currency) : "") },
			{ label: __("Balance"), num: true, html: (r) => `<b class="${flt(r.balance) < 0 ? "aqd-neg" : ""}">${this.money_in(r.balance, r.account_currency)}</b>` },
		], d.transactions, { empty_message: __("No entries in this period") });

		this.table("topups", [
			{ label: __("Date"), html: (r) => this.date(r.posting_date) },
			{ label: __("Account"), clip: true, html: acc_name },
			{ label: __("Entry"), html: entry },
			{ label: __("From"), clip: true, html: (r) => this.esc(r.against || r.party || "") },
			{ label: __("Amount"), num: true, html: (r) => `<b class="aqd-pos">${this.money_in(r.debit, r.account_currency)}</b>` },
		], d.topups, { empty_message: __("No top-ups in this period") });
	}

	render_accounts() {
		const d = this.data;
		const tone = (a) => (a.balance < 0 ? "red" : a.low ? "red" : a.used_pct != null && a.used_pct >= 80 ? "amber" : "green");
		const status = (a) => a.balance < 0 ? __("Overdrawn") : a.low ? __("Below alert") : a.used_pct != null && a.used_pct >= 80 ? __("Top up soon") : __("OK");
		this.table("accounts", [
			{
				label: __("Account"), html: (a) => `${this.link("Account", a.account, a.account_name)}`
					+ `<div class="aqd-small">${this.esc(a.account_currency)}${a.user ? ` · ${this.esc(frappe.user.full_name(a.user))}` : ""}</div>`,
			},
			{ label: __("Opening"), num: true, html: (a) => this.money_in(a.opening, a.account_currency) },
			{ label: __("In"), num: true, html: (a) => (flt(a.money_in) ? `<span class="aqd-pos">${this.money_in(a.money_in, a.account_currency)}</span>` : "—") },
			{ label: __("Out"), num: true, html: (a) => (flt(a.money_out) ? this.money_in(a.money_out, a.account_currency) : "—") },
			{ label: __("Balance"), num: true, html: (a) => `<b class="${a.balance < 0 ? "aqd-neg" : ""}">${this.money_in(a.balance, a.account_currency)}</b>` },
			{
				label: __("Float Used"), num: true, html: (a) => a.used_pct == null ? "—"
					: `${flt(a.used_pct).toFixed(0)}%${this.bar(Math.min(Math.max(a.used_pct, 0), 100), 100, tone(a))}`,
			},
			{ label: __("Top-up Needed"), num: true, html: (a) => (a.topup_needed ? this.money_in(a.topup_needed, a.account_currency) : "—") },
			{ label: __("Status"), html: (a) => `<span class="aqd-pill ${tone(a)}">${status(a)}</span>` },
		], d.accounts, { empty_message: __("No accounts") });
	}

	render_attention() {
		const icons = { danger: "!", warning: "!", info: "i", good: "✓" };
		const items = this.data.attention;
		const serious = items.filter((i) => i.level === "danger").length;
		this.$root.find('[data-count="attention"]').text(serious).prop("hidden", !serious);
		this.section("attention").html(items.map((a) => `
			<div class="aqd-alert ${a.level}">
				<div class="aqd-alert-dot">${icons[a.level]}</div>
				<div class="aqd-alert-body">
					<div class="aqd-alert-title"><span>${this.esc(a.title)}</span></div>
					<div class="aqd-alert-detail">${this.esc(a.detail)}</div>
				</div>
			</div>`).join(""));
	}
}
