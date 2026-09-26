// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt
//
// Shared base for every Aqiq dashboard page: filter bar, period toggle,
// light/dark toggle (light by default), KPI tiles, ranked lists, tables
// and theme-aware charts. Each page subclasses aqiq_dashboards.Dashboard.

frappe.provide("aqiq_dashboards");

aqiq_dashboards.THEME_KEY = "aqiq_dashboards_theme";

aqiq_dashboards.PALETTES = {
	light: ["#006eb6", "#0b1f3a", "#16a34a", "#5aa6dc", "#64748b", "#a8d1ee", "#86d19f"],
	dark: ["#3a9be0", "#dce6f7", "#22c55e", "#8cc4ec", "#94a0b4", "#1d5f8f", "#15803d"],
};

aqiq_dashboards.PERIOD_PRESETS = {
	Daily: () => [frappe.datetime.add_days(frappe.datetime.get_today(), -29), frappe.datetime.get_today()],
	Monthly: () => [frappe.datetime.add_months(frappe.datetime.month_start(), -11), frappe.datetime.get_today()],
	Quarterly: () => [frappe.datetime.add_months(frappe.datetime.quarter_start(), -9), frappe.datetime.get_today()],
	Annually: () => [frappe.datetime.add_months(frappe.datetime.year_start(), -48), frappe.datetime.get_today()],
};

aqiq_dashboards.ICONS = {
	sun: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>`,
	moon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>`,
};

aqiq_dashboards.Dashboard = class Dashboard {
	/**
	 * cfg: {
	 *   title, subtitle, method,
	 *   filters: [extra page field definitions],
	 *   periods: true (show Daily/Monthly/Quarterly/Annually toggle),
	 *   default_period: "Monthly",
	 * }
	 * Subclasses implement layout() -> HTML string and render().
	 */
	constructor(page, cfg) {
		this.page = page;
		this.cfg = Object.assign({ periods: true, default_period: "Monthly", filters: [] }, cfg);
		this.period = this.cfg.default_period;
		this.theme = this.load_theme();
		this.charts = {};
		this.request_id = 0;
		this.silent = false;
		this.data = null;

		this.make_filters();
		this.make_shell();
		this.bind();

		if (this.cfg.periods) {
			this.apply_period(this.period);
		} else {
			const [from, to] = aqiq_dashboards.PERIOD_PRESETS[this.period]();
			this.set_dates(from, to);
		}
	}

	// ---------- filters ----------

	make_filters() {
		const change = () => !this.silent && this.refresh();
		this.fields = {};

		const defs = [
			{
				fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company",
				default: frappe.defaults.get_user_default("Company"), reqd: 1,
			},
			{ fieldname: "from_date", label: __("From"), fieldtype: "Date", reqd: 1 },
			{ fieldname: "to_date", label: __("To"), fieldtype: "Date", reqd: 1 },
			...this.cfg.filters,
		];

		defs.forEach((df) => {
			this.fields[df.fieldname] = this.page.add_field(Object.assign({}, df, { change }));
		});

		this.page.set_secondary_action(__("Refresh"), () => this.refresh(), "refresh");
	}

	get_filters() {
		const out = { period: this.period };
		Object.entries(this.fields).forEach(([k, f]) => {
			out[k] = f.get_value() || null;
		});
		return out;
	}

	set_dates(from, to) {
		this.silent = true;
		return Promise.all([
			this.fields.from_date.set_value(from),
			this.fields.to_date.set_value(to),
		]).then(() => {
			this.silent = false;
			this.refresh();
		});
	}

	apply_period(period) {
		this.period = period;
		this.$root.find("[data-period]").removeClass("active")
			.filter(`[data-period="${period}"]`).addClass("active");
		const [from, to] = aqiq_dashboards.PERIOD_PRESETS[period]();
		this.set_dates(from, to);
	}

	// ---------- shell ----------

	make_shell() {
		const periods = this.cfg.periods
			? `<div class="aqd-seg" role="group">${Object.keys(aqiq_dashboards.PERIOD_PRESETS).map((p) =>
				`<button type="button" data-period="${p}">${__(p)}</button>`).join("")}</div>`
			: "";

		this.$root = $(`
			<div class="aqd" data-theme="${this.theme}">
				<div class="aqd-toolbar">
					<div class="aqd-toolbar-left">
						<div>
							<div class="aqd-heading">${this.cfg.title}</div>
							<div class="aqd-range"></div>
						</div>
					</div>
					<div class="aqd-toolbar-right">
						${periods}
						<button type="button" class="aqd-icon-btn" data-action="theme"></button>
					</div>
				</div>
				<div class="aqd-content">${this.layout()}</div>
			</div>
		`).appendTo(this.page.main);

		this.update_theme_button();
	}

	bind() {
		this.$root.on("click", "[data-period]", (e) => this.apply_period($(e.currentTarget).attr("data-period")));
		this.$root.on("click", "[data-action=theme]", () => this.toggle_theme());
	}

	layout() {
		return "";
	}

	// ---------- theme ----------

	load_theme() {
		try {
			return localStorage.getItem(aqiq_dashboards.THEME_KEY) === "dark" ? "dark" : "light";
		} catch (e) {
			return "light";
		}
	}

	toggle_theme() {
		this.theme = this.theme === "dark" ? "light" : "dark";
		try {
			localStorage.setItem(aqiq_dashboards.THEME_KEY, this.theme);
		} catch (e) {
			// storage unavailable; theme still applies for this session
		}
		this.$root.attr("data-theme", this.theme);
		this.update_theme_button();
		if (this.data) this.render(); // charts pick colours at draw time
	}

	update_theme_button() {
		const dark = this.theme === "dark";
		this.$root.find("[data-action=theme]")
			.html(dark ? aqiq_dashboards.ICONS.sun : aqiq_dashboards.ICONS.moon)
			.attr("title", dark ? __("Switch to light mode") : __("Switch to dark mode"));
	}

	colors(...idx) {
		const p = aqiq_dashboards.PALETTES[this.theme];
		return idx.length ? idx.map((i) => p[i]) : p;
	}

	// ---------- data ----------

	refresh() {
		// filters handed over by another dashboard (e.g. Executive → Sales)
		const ro = frappe.route_options;
		if (ro && Object.keys(ro).some((k) => this.fields[k] || k === "period")) {
			frappe.route_options = null;
			return this.apply_route_options(ro).then(() => this.refresh());
		}

		const f = this.get_filters();
		if (!f.company || !f.from_date || !f.to_date) return;

		const id = ++this.request_id;
		this.$root.addClass("aqd-loading");
		this.$root.find(".aqd-range").text(
			`${frappe.datetime.str_to_user(f.from_date)} – ${frappe.datetime.str_to_user(f.to_date)}`
		);

		frappe.call({ method: this.cfg.method, args: f }).then((r) => {
			if (id !== this.request_id) return; // superseded by a newer request
			this.data = r.message;
			this.render();
		}).always(() => {
			if (id === this.request_id) this.$root.removeClass("aqd-loading");
		});
	}

	apply_route_options(ro) {
		if (ro.period && aqiq_dashboards.PERIOD_PRESETS[ro.period]) {
			this.period = ro.period;
			this.$root.find("[data-period]").removeClass("active")
				.filter(`[data-period="${ro.period}"]`).addClass("active");
		}
		this.silent = true;
		const sets = Object.entries(ro)
			.filter(([k]) => this.fields[k])
			.map(([k, v]) => this.fields[k].set_value(v));
		return Promise.all(sets).then(() => {
			this.silent = false;
		});
	}

	render() {}

	// ---------- formatting ----------

	esc(v) {
		return frappe.utils.escape_html(v == null ? "" : String(v));
	}

	money(v) {
		return format_currency(v || 0, this.data.currency, 0);
	}

	qty(v) {
		return format_number(v || 0, null, flt(v) % 1 ? 2 : 0);
	}

	pct(v) {
		return `${flt(v, 1).toFixed(1)}%`;
	}

	date(v) {
		return v ? frappe.datetime.str_to_user(v) : "";
	}

	link(doctype, name, label) {
		if (!name) return "";
		const slug = frappe.router.slug(doctype);
		return `<a href="/app/${slug}/${encodeURIComponent(name)}" title="${this.esc(name)}">${this.esc(label || name)}</a>`;
	}

	delta(curr, prev, higher_is_good = true) {
		if (!prev) return `<span class="aqd-delta flat">—</span>${__("no prior period data")}`;
		const change = ((curr - prev) / Math.abs(prev)) * 100;
		const up = change >= 0;
		const cls = Math.abs(change) < 0.05 ? "flat" : up === higher_is_good ? "good" : "bad";
		return `<span class="aqd-delta ${cls}">${up ? "▲" : "▼"} ${Math.abs(change).toFixed(1)}%</span>${__("vs previous period")}`;
	}

	empty(msg) {
		return `<div class="aqd-empty">${msg || __("Nothing to show for this period")}</div>`;
	}

	// ---------- building blocks ----------

	card(key, title, sub, { chart = false, actions = "" } = {}) {
		const body = chart ? `<div data-chart="${key}"></div>` : `<div data-section="${key}"></div>`;
		return `
			<div class="aqd-card">
				<div class="aqd-card-head">
					<div>
						<div class="aqd-title">${title}</div>
						${sub ? `<div class="aqd-sub" data-sub="${key}">${sub}</div>` : ""}
					</div>
					${actions}
				</div>
				${body}
			</div>`;
	}

	seg(name, options) {
		return `<div class="aqd-seg aqd-seg-sm" data-seg="${name}">${options.map(([v, l], i) =>
			`<button type="button" data-value="${v}" class="${i === 0 ? "active" : ""}">${l}</button>`).join("")}</div>`;
	}

	on_seg(name, handler) {
		this.$root.on("click", `[data-seg="${name}"] button`, (e) => {
			const $b = $(e.currentTarget);
			$b.addClass("active").siblings().removeClass("active");
			handler($b.attr("data-value"));
		});
	}

	section(key) {
		return this.$root.find(`[data-section="${key}"]`);
	}

	kpis(cards) {
		this.$root.find(".aqd-kpis").html(cards.map((c) => `
			<div class="aqd-kpi aqd-tone-${c.tone || "blue"}">
				<div class="aqd-kpi-label">${c.label}</div>
				<div class="aqd-kpi-value">${c.value}</div>
				<div class="aqd-kpi-foot">${c.foot || ""}</div>
			</div>`).join(""));
		this.fit(".aqd-kpi-value");
	}

	/** Shrink large figures until they fit their box on one line. */
	fit(selector, min = 14) {
		requestAnimationFrame(() => {
			this.$root.find(selector).each((_i, el) => {
				el.style.fontSize = "";
				let size = parseFloat(getComputedStyle(el).fontSize);
				while (el.scrollWidth > el.clientWidth && size > min) {
					size -= 1;
					el.style.fontSize = `${size}px`;
				}
			});
		});
	}

	chart(key, opts) {
		const $el = this.$root.find(`[data-chart="${key}"]`);
		$el.empty();
		const datasets = (opts.data && opts.data.datasets) || [];
		const has_data = datasets.some((d) => (d.values || []).some((v) => flt(v) !== 0));
		if (!has_data) {
			$el.html(this.empty(opts.empty_message));
			return;
		}
		this.charts[key] = new frappe.Chart($el[0], Object.assign({
			height: 280,
			tooltipOptions: { formatTooltipY: (v) => this.money(v) },
		}, opts));
	}

	ranked(key, rows, { label, value, sub, bar, tone = "" }) {
		if (!rows || !rows.length) return this.section(key).html(this.empty());
		const max = Math.max(...rows.map((r) => Math.abs(flt(bar(r))))) || 1;
		this.section(key).html(rows.map((r, i) => `
			<div class="aqd-rank-row">
				<div class="aqd-rank-no">${i + 1}</div>
				<div class="aqd-rank-body">
					<div class="aqd-rank-top">
						<div class="aqd-rank-label">${label(r)}</div>
						<div class="aqd-rank-value">${value(r)}</div>
					</div>
					<div class="aqd-bar ${tone}"><span style="width:${(Math.abs(flt(bar(r))) / max) * 100}%"></span></div>
					<div class="aqd-rank-sub">${sub ? sub(r) : ""}</div>
				</div>
			</div>`).join(""));
	}

	/** columns: [{ label, num: bool, html: (row) => string }] */
	table(key, columns, rows, { row_class, empty_message } = {}) {
		if (!rows || !rows.length) return this.section(key).html(this.empty(empty_message));
		this.section(key).html(`
			<div class="aqd-table-wrap"><table class="aqd-table">
				<thead><tr>${columns.map((c) => `<th class="${c.num ? "num" : ""}">${c.label}</th>`).join("")}</tr></thead>
				<tbody>${rows.map((r) => `
					<tr class="${row_class ? row_class(r) : ""}">${columns.map((c) =>
						`<td class="${c.num ? "num" : ""} ${c.clip ? "clip" : ""}">${c.html(r)}</td>`).join("")}</tr>`).join("")}
				</tbody>
			</table></div>`);
	}

	item_label(r) {
		return this.link("Item", r.item_code, r.item_name || r.item_code);
	}

	/** Leaderboard of invoice owners: avatar, full name, email, sales and share. */
	sales_team(key, rows, { compact = false } = {}) {
		const person = (r) => `
			<div class="aqd-person">
				${frappe.avatar(r.user, "avatar-small")}
				<div class="aqd-person-text">
					<div class="aqd-person-name">${this.esc(r.full_name)}</div>
					<div class="aqd-small">${this.esc(r.email)}</div>
				</div>
			</div>`;
		const share = (r) => `${this.pct(r.share)}<div class="aqd-bar aqd-bar-sm green"><span style="width:${Math.min(r.share, 100)}%"></span></div>`;

		const columns = compact
			? [
				{ label: __("Sales Person"), html: person },
				{ label: __("Sales"), num: true, html: (r) => `<b>${this.money(r.amount)}</b>` },
				{ label: __("Share"), num: true, html: share },
			]
			: [
				{ label: "#", html: (r) => `<span class="aqd-rank-no">${rows.indexOf(r) + 1}</span>` },
				{ label: __("Sales Person"), html: person },
				{ label: __("Sales (Incl. VAT)"), num: true, html: (r) => `<b>${this.money(r.amount)}</b>` },
				{ label: __("Share"), num: true, html: share },
				{ label: __("Invoices"), num: true, html: (r) => r.invoices },
				{ label: __("Customers"), num: true, html: (r) => r.customers },
				{ label: __("Avg Invoice"), num: true, html: (r) => this.money(r.avg_invoice) },
				{ label: __("Returns"), num: true, html: (r) => (r.returns ? `<span class="aqd-neg">${this.money(r.returns)}</span>` : "—") },
			];
		this.table(key, columns, rows, { empty_message: __("No sales in this period") });
	}

	/** Small ratio tiles: [{ label, value, hint, state: good|warn|bad }] */
	metrics(key, tiles) {
		this.section(key).html(`<div class="aqd-metrics">${tiles.map((t) => `
			<div class="aqd-metric ${t.state || ""}">
				<div class="aqd-metric-label">${t.label}</div>
				<div class="aqd-metric-value">${t.value}</div>
				<div class="aqd-metric-hint">${t.hint || ""}</div>
			</div>`).join("")}</div>`);
	}

	/** Working-capital tiles from the accounting ratios payload. */
	ratio_tiles(r, extra = []) {
		const days = (v) => (v == null ? "—" : `${format_number(v, null, 0)} ${__("days")}`);
		const state = (v, good, warn, lower_is_better = true) => {
			if (v == null) return "";
			if (lower_is_better) return v <= good ? "good" : v <= warn ? "warn" : "bad";
			return v >= good ? "good" : v >= warn ? "warn" : "bad";
		};
		return [
			{ label: __("Days Sales Outstanding"), value: days(r.dso), hint: __("Average days customers take to pay"), state: state(r.dso, 30, 60) },
			{ label: __("Days Payables Outstanding"), value: days(r.dpo), hint: __("Average days we take to pay suppliers"), state: r.dpo == null || r.dso == null ? "" : r.dpo >= r.dso ? "good" : "warn" },
			{ label: __("Collection Rate"), value: r.collection_rate == null ? "—" : this.pct(r.collection_rate), hint: __("Collections ÷ sales billed in the period"), state: state(r.collection_rate, 90, 70, false) },
			{ label: __("Overdue Receivables"), value: r.overdue_share == null ? "—" : this.pct(r.overdue_share), hint: __("Share of receivables past due"), state: state(r.overdue_share, 20, 40) },
			...extra,
		];
	}

	/** Receivable / payable ageing strip from [{ key, label, amount, share }]. */
	aging(key, buckets, total) {
		if (!total) return this.section(key).html(this.empty(__("Nothing outstanding")));
		const tones = { current: "green", d30: "", d60: "", d90: "red", d90p: "red" };
		this.section(key).html(`
			<div class="aqd-aging">${buckets.map((b) => `
				<div class="aqd-aging-cell">
					<div class="l">${__(b.label)}</div>
					<div class="v ${b.key === "d90p" && b.amount ? "aqd-neg" : ""}">${this.money(b.amount)}</div>
					<div class="aqd-bar aqd-bar-sm ${tones[b.key]}"><span style="width:${b.share}%"></span></div>
					<div class="p">${this.pct(b.share)}</div>
				</div>`).join("")}
			</div>`);
		this.fit(".aqd-aging-cell .v", 11);
	}
};
