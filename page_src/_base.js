// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt
//
// Shared base for every Aqiq dashboard page. Follows the harvesting dashboard pattern:
//  - this file is copied into each page's own .js by build_pages.py, so a page ships
//    everything it needs with the page itself (no app_include, no bench build, nothing
//    for a browser or Cloudflare to serve stale)
//  - renders into page.body and lifts the desk container cap: true full width
//  - filter bar lives inside the body (frappe.ui.form.make_control), sticky at the top
//  - frappe.call with callback / always; numbers and tables render first, charts after
//    Chart.js loads, and a failed Chart.js load never blocks the page
// Each page subclasses aqiq_dashboards.Dashboard and implements layout() and render().

frappe.provide("aqiq_dashboards");

aqiq_dashboards.THEME_KEY = "aqiq_dashboards_theme";
aqiq_dashboards.CHART_SOURCES = [
	"/assets/aqiq_dashboards/js/lib/chart.umd.min.js",
	"https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.0/chart.umd.min.js",
];

/** Monday of the current week (weeks run Monday to Sunday, as in the weekly trend buckets). */
aqiq_dashboards.week_start = function () {
	const t = frappe.datetime.str_to_obj(frappe.datetime.get_today());
	t.setDate(t.getDate() - ((t.getDay() + 6) % 7));
	return frappe.datetime.obj_to_str(t);
};

aqiq_dashboards.quarter_start = function () {
	const t = frappe.datetime.str_to_obj(frappe.datetime.get_today());
	const m = Math.floor(t.getMonth() / 3) * 3;
	return frappe.datetime.obj_to_str(new Date(t.getFullYear(), m, 1));
};

/** Each toggle selects the current period up to today. */
aqiq_dashboards.PERIOD_PRESETS = {
	Daily: () => [frappe.datetime.get_today(), frappe.datetime.get_today()],
	Weekly: () => [aqiq_dashboards.week_start(), frappe.datetime.get_today()],
	Monthly: () => [frappe.datetime.month_start(), frappe.datetime.get_today()],
	Quarterly: () => [aqiq_dashboards.quarter_start(), frappe.datetime.get_today()],
	Annually: () => [frappe.datetime.year_start(), frappe.datetime.get_today()],
};

aqiq_dashboards.COMPARE_LABELS = {
	Daily: "vs yesterday",
	Weekly: "vs same days last week",
	Monthly: "vs same days last month",
	Quarterly: "vs same days last quarter",
	Annually: "vs same days last year",
	Custom: "vs previous period",
};

aqiq_dashboards.ICONS = {
	sun: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>`,
	moon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>`,
	refresh: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><polyline points="21 3 21 9 15 9"/></svg>`,
	download: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12"/><polyline points="7 10 12 15 17 10"/><path d="M5 21h14"/></svg>`,
};

/** Load Chart.js from the app, falling back to the CDN. Always resolves (never blocks the page). */
aqiq_dashboards.load_chartjs = function () {
	if (window.Chart) return Promise.resolve();
	if (aqiq_dashboards._chartjs) return aqiq_dashboards._chartjs;
	aqiq_dashboards._chartjs = new Promise((resolve) => {
		const sources = aqiq_dashboards.CHART_SOURCES.slice();
		const next = () => {
			if (window.Chart || !sources.length) return resolve();
			const s = document.createElement("script");
			s.src = sources.shift();
			s.onload = () => resolve();
			s.onerror = next;
			document.head.appendChild(s);
		};
		next();
		setTimeout(resolve, 10000);
	});
	return aqiq_dashboards._chartjs;
};

aqiq_dashboards.Dashboard = class Dashboard {
	/**
	 * cfg: { title, method, filters: [{ fieldname, label, fieldtype, options }], periods: true, default_period }
	 * Subclasses implement layout() -> HTML string and render().
	 */
	constructor(page, cfg) {
		this.page = page;
		this.$wrapper = $(page.body);
		this.cfg = Object.assign({ periods: true, default_period: "Monthly", filters: [] }, cfg);
		this.period = this.cfg.default_period;
		this.theme = this.load_theme();
		this.charts = {};
		this.data = null;
		this._loading = false;
		this._pending = false;
		this._suspend = false;

		this.make_shell();
		this.full_width();
		this.make_filters();
		this.bind();

		this.set_range(...aqiq_dashboards.PERIOD_PRESETS[this.period]());
		this.show();
	}

	// ---------- page chrome ----------

	full_width() {
		// Exactly as the harvesting dashboard: lift the desk container cap for this page only.
		this.$wrapper.closest(".container").css({
			"max-width": "100%", width: "100%", "padding-left": "0", "padding-right": "0", margin: "0",
		});
		this.$wrapper.closest(".page-body").css({ "max-width": "100%", padding: "0" });
	}

	make_shell() {
		const periods = this.cfg.periods
			? `<div class="aqd-filter aqd-filter-period">
				<label>${__("Period")}</label>
				<div class="aqd-seg" role="group">${Object.keys(aqiq_dashboards.PERIOD_PRESETS).map((p) =>
					`<button type="button" data-period="${p}" class="${p === this.period ? "active" : ""}">${__(p)}</button>`).join("")}</div>
			</div>`
			: "";
		const filters = [
			{ fieldname: "company", label: __("Company") },
			{ fieldname: "from_date", label: __("From Date") },
			{ fieldname: "to_date", label: __("To Date") },
			...this.cfg.filters,
		];

		this.$wrapper.html(`
			<div class="aqd" data-theme="${this.theme}">
				${this.top()}
				<div class="aqd-filter-bar">
					${periods}
					${filters.map((df) => `
						<div class="aqd-filter">
							<label>${df.label}</label>
							<div class="aqd-control" data-control="${df.fieldname}"></div>
						</div>`).join("")}
					<div class="aqd-filter aqd-filter-actions">
						<button type="button" class="aqd-icon-btn primary" data-action="refresh" title="${__("Refresh now")}">${aqiq_dashboards.ICONS.refresh}</button>
						<div class="aqd-dl">
							<button type="button" class="aqd-icon-btn" data-action="download" title="${__("Download")}">${aqiq_dashboards.ICONS.download}</button>
							<div class="aqd-dl-menu" hidden>
								<button type="button" data-download="pdf"><b>PDF</b><span>${__("Print-ready, as shown")}</span></button>
								<button type="button" data-download="xlsx"><b>Excel</b><span>${__("KPIs, tables and chart data")}</span></button>
							</div>
						</div>
						<button type="button" class="aqd-icon-btn" data-action="theme"></button>
					</div>
				</div>
				<div class="aqd-body">
					<div class="aqd-toolbar">
						<div>
							<div class="aqd-heading">${this.cfg.title}</div>
							<div class="aqd-range"></div>
						</div>
						<span class="aqd-updated"></span>
					</div>
					<div class="aqd-error" hidden></div>
					<div class="aqd-content">${this.layout()}</div>
				</div>
			</div>
		`);
		this.$root = this.$wrapper.find(".aqd");
		this.update_theme_button();
	}

	make_filters() {
		this.state = { from_date: null, to_date: null };
		this.fields = {};
		[
			{ fieldname: "company", fieldtype: "Link", options: "Company", placeholder: __("Company") },
			{ fieldname: "from_date", fieldtype: "Date", placeholder: __("From") },
			{ fieldname: "to_date", fieldtype: "Date", placeholder: __("To") },
			...this.cfg.filters.map((df) => Object.assign({ placeholder: df.label }, df)),
		].forEach((df) => {
			const control = frappe.ui.form.make_control({
				parent: this.$root.find(`[data-control="${df.fieldname}"]`),
				df: Object.assign({}, df, { label: "", change: () => this.on_field_change(df.fieldname) }),
				render_input: true,
			});
			this.fields[df.fieldname] = control;
		});
		this._suspend = true;
		this.fields.company.set_value(frappe.defaults.get_user_default("Company") || "");
		this._suspend = false;
	}

	/** A field changed. Dates typed by hand make the period Custom; programmatic sets are ignored. */
	on_field_change(fieldname) {
		if (this._suspend) return;
		if (fieldname === "from_date" || fieldname === "to_date") {
			const value = this.fields[fieldname].get_value();
			if (!value || value === this.state[fieldname]) return; // echo of our own set_value
			this.state[fieldname] = value;
			this.set_period_button("Custom");
		}
		this.auto_refresh();
	}

	/** Set the date range held by the dashboard (the source of truth) and show it in the controls. */
	set_range(from, to) {
		this.state.from_date = from;
		this.state.to_date = to;
		this._suspend = true;
		this.fields.from_date.set_value(from);
		this.fields.to_date.set_value(to);
		this._suspend = false;
	}

	set_period_button(period) {
		this.period = period;
		this.$root.find("[data-period]").removeClass("active");
		if (period !== "Custom") this.$root.find(`[data-period="${period}"]`).addClass("active");
	}

	compare_label() {
		return __(aqiq_dashboards.COMPARE_LABELS[this.period] || aqiq_dashboards.COMPARE_LABELS.Custom);
	}

	/** Subtitle suffix for trend charts, which break the period down one level finer. */
	trend_label() {
		const grain = { Daily: __("by day"), Weekly: __("by week"), Monthly: __("by month"), Quarterly: __("by quarter"), Annually: __("by year") };
		const g = this.data && (this.data.trend || this.data.pl_trend || this.data.pulse || {}).grain;
		return this.period === "Daily" ? __("last 14 days") : grain[g] || "";
	}

	bind() {
		this.$root.on("click", "[data-period]", (e) => this.apply_period($(e.currentTarget).attr("data-period")));
		this.$root.on("click", "[data-action=theme]", () => this.toggle_theme());
		this.$root.on("click", "[data-action=refresh]", () => this.refresh(true));
		this.$root.on("click", "[data-action=download]", (e) => {
			e.stopPropagation();
			this.$root.find(".aqd-dl-menu").prop("hidden", (_i, h) => !h);
		});
		this.$root.on("click", "[data-download]", (e) => {
			const kind = $(e.currentTarget).attr("data-download");
			this.$root.find(".aqd-dl-menu").prop("hidden", true);
			if (!this.data) return frappe.show_alert({ message: __("Wait for the dashboard to load"), indicator: "orange" });
			kind === "pdf" ? this.download_pdf() : this.download_xlsx();
		});
		$(document).on("click", () => this.$root && this.$root.find(".aqd-dl-menu").prop("hidden", true));
	}

	/** Optional HTML above the filter bar (the Executive dashboard's module links). */
	top() {
		return "";
	}

	layout() {
		return "";
	}

	render() {}

	// ---------- filters & periods ----------

	get_filters() {
		const out = { period: this.period };
		Object.entries(this.fields).forEach(([k, f]) => {
			out[k] = f.get_value() || null;
		});
		// dates come from the dashboard's own state, never read back from the controls
		out.from_date = this.state.from_date;
		out.to_date = this.state.to_date;
		return out;
	}

	auto_refresh() {
		clearTimeout(this._timer);
		this._timer = setTimeout(() => {
			if (JSON.stringify(this.get_filters()) !== this._last) this.refresh();
		}, 500);
	}

	apply_period(period) {
		this.set_period_button(period);
		this.set_range(...aqiq_dashboards.PERIOD_PRESETS[period]());
		this.refresh();
	}

	/** Called on first load and each time the page is shown: loads only when needed. */
	show() {
		const ro = frappe.route_options;
		if (ro && Object.keys(ro).some((k) => this.fields[k] || k === "period")) {
			frappe.route_options = null;
			this.set_period_button(ro.period && (aqiq_dashboards.PERIOD_PRESETS[ro.period] || ro.period === "Custom") ? ro.period : this.period);
			this._suspend = true;
			Object.entries(ro).forEach(([k, v]) => {
				if (this.fields[k] && k !== "from_date" && k !== "to_date") this.fields[k].set_value(v);
			});
			this._suspend = false;
			if (ro.from_date && ro.to_date) this.set_range(ro.from_date, ro.to_date);
			return this.refresh();
		}
		if (!this.data) this.refresh();
	}

	// ---------- data ----------

	refresh(force = false) {
		if (this._loading) {
			this._pending = true;
			return;
		}
		const f = this.get_filters();
		if (!f.company) {
			// the company control fills asynchronously on first load; try again shortly
			clearTimeout(this._retry);
			this._retry = setTimeout(() => this.refresh(force), 300);
			return;
		}

		this._loading = true;
		this._last = JSON.stringify(f);
		this.$root.addClass("aqd-loading");
		this.$root.find(".aqd-error").prop("hidden", true);
		this.$root.find(".aqd-range").text(`${this.date(f.from_date)} – ${this.date(f.to_date)}`);

		frappe.call({
			method: this.cfg.method,
			args: Object.assign({}, f, { refresh: force ? 1 : 0 }),
			callback: (r) => {
				this.data = r.message || null;
				if (!this.data) return;
				this.safe_render();
				const now = new Date();
				this.$root.find(".aqd-updated").text(__("Updated {0}", [
					`${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`]));
				if (!window.Chart) aqiq_dashboards.load_chartjs().then(() => window.Chart && this.safe_render());
			},
			error: () => this.show_error(__("The dashboard could not load its data. Check the Error Log for details.")),
			always: () => {
				this._loading = false;
				this.$root.removeClass("aqd-loading");
				if (this._pending) {
					this._pending = false;
					this.auto_refresh();
				}
			},
		});
	}

	/** Render, and if anything throws, show it on the page rather than leaving it blank. */
	safe_render() {
		try {
			this.render();
			this.$root.find("[data-trend-sub]").each((_i, el) => {
				const base = $(el).attr("data-trend-sub");
				const extra = this.trend_label();
				$(el).text(extra ? `${base} · ${extra}` : base);
			});
		} catch (e) {
			console.error(e); // eslint-disable-line no-console
			this.show_error(`${__("Something went wrong drawing this dashboard")}: ${this.esc(e.message)}`);
		}
	}

	show_error(msg) {
		this.$root.find(".aqd-error").html(msg).prop("hidden", false);
	}

	// ---------- downloads ----------

	/** Filters as label / value pairs, for the PDF header and the Excel summary. */
	filter_summary() {
		const out = [
			[__("Company"), this.fields.company.get_value() || ""],
			[__("Period"), this.period === "Custom" ? __("Custom") : __(this.period)],
			[__("From Date"), this.date(this.state.from_date)],
			[__("To Date"), this.date(this.state.to_date)],
		];
		this.cfg.filters.forEach((df) => {
			const v = this.fields[df.fieldname] && this.fields[df.fieldname].get_value();
			if (v) out.push([df.label, v]);
		});
		return out;
	}

	card_title(el) {
		const $t = $(el).closest(".aqd-card").find(".aqd-title").first().clone();
		$t.find(".aqd-count").remove();
		return $t.text().replace(/\s+/g, " ").trim();
	}

	/** Visible text of an element, with a space between child elements ("▲ 4% vs last month"). */
	text(el) {
		const $c = $(el).clone();
		$c.find("*").each((_i, c) => $(c).append(" "));
		return $c.text().replace(/\s+/g, " ").trim();
	}

	/** Excel: a Summary sheet (filters, KPI tiles, alerts), one sheet per table and per chart. */
	download_xlsx() {
		const sheets = [];
		const company = this.fields.company.get_value() || "";

		const summary = [[__("Measure"), __("Value"), __("Detail")]];
		this.filter_summary().forEach(([k, v]) => summary.push([k, v, ""]));
		summary.push(["", "", ""]);
		this.$root.find(".aqd-kpi").each((_i, el) => {
			const $v = $(el).find(".aqd-kpi-value");
			const shown = this.text($v);
			const full = $v.attr("title") || "";
			// abbreviated money (1.2M) exports its full value; any other tooltip goes to Detail
			const compact = /\d[KMB]$/.test(shown) && full;
			const detail = [this.text($(el).find(".aqd-kpi-foot")), !compact && full ? full : ""].filter(Boolean).join(" · ");
			summary.push([this.text($(el).find(".aqd-kpi-label")), compact ? full : shown, detail]);
		});
		this.$root.find(".aqd-alert").each((_i, el) => {
			summary.push([this.text($(el).find(".aqd-alert-title")), "", this.text($(el).find(".aqd-alert-detail"))]);
		});
		sheets.push({ name: __("Summary"), caption: `${this.cfg.title} · ${company}`, rows: summary });

		this.$root.find(".aqd-content table.aqd-table").each((_i, table) => {
			const rows = [];
			$(table).find("tr").each((_j, tr) => {
				rows.push($(tr).children("th,td").map((_k, c) => this.text(c)).get());
			});
			if (rows.length > 1) sheets.push({ name: this.card_title(table), rows });
		});

		Object.entries(this.charts).forEach(([key, chart]) => {
			const canvas = this.$root.find(`canvas[data-chart="${key}"]`)[0];
			if (!chart || !canvas || !$(canvas).is(":visible")) return;
			const labels = chart.data.labels || [];
			const sets = (chart.data.datasets || []).filter((ds) => ds.data && ds.data.length);
			if (!labels.length || !sets.length) return;
			const title = this.card_title(canvas);
			const rows = [["", ...sets.map((ds) => ds.label || title || __("Value"))]];
			labels.forEach((label, i) => rows.push([Array.isArray(label) ? label.join(" ") : label, ...sets.map((ds) => {
				const v = ds.data[i];
				return v && typeof v === "object" ? (v.x ?? v.y ?? "") : v;
			})]));
			const suffix = ` (${__("chart")})`;
			const short_title = title.length + suffix.length > 31 ? `${title.slice(0, 30 - suffix.length).trim()}…` : title;
			sheets.push({ name: `${short_title}${suffix}`, rows });
		});

		const method = this.cfg.export_method || this.cfg.method.replace(/\.[^.]+\.get_dashboard_data$/, ".export.download_xlsx");
		open_url_post(`/api/method/${method}`, {
			title: `${this.cfg.title} ${company}`.trim(),
			sheets: JSON.stringify(sheets),
		});
	}

	/** PDF: a light, print-ready copy of the dashboard with charts frozen as images, then the
	 * browser print dialog ("Save as PDF"). The live page is restored afterwards. */
	download_pdf() {
		const was_dark = this.theme === "dark";
		this._printing = true;
		if (was_dark) this.$root.attr("data-theme", "light");
		this.safe_render(); // redraw charts in light colours, without animation

		const $copy = this.$root.clone(false);
		$copy.attr("data-theme", "light").addClass("aqd-print");
		$copy.find(".aqd-top, .aqd-filter-bar, .aqd-updated, .aqd-error, .aqd-dl-menu").remove();
		const originals = this.$root.find("canvas").get();
		$copy.find("canvas").each((i, c) => {
			const src = originals[i];
			if (src && $(src).is(":visible") && src.width) {
				$(c).replaceWith(`<img class="aqd-print-img" src="${src.toDataURL("image/png")}" alt="">`);
			}
		});
		const meta = this.filter_summary().map(([k, v]) => `<span><b>${this.esc(k)}:</b> ${this.esc(v)}</span>`).join("");
		$copy.find(".aqd-toolbar").after(
			`<div class="aqd-print-meta">${meta}<span><b>${__("Printed")}:</b> ${this.esc(frappe.datetime.str_to_user(frappe.datetime.now_datetime()))}</span></div>`
		);

		const $holder = $('<div class="aqd-print-root"></div>').append($copy).appendTo(document.body);
		document.body.classList.add("aqd-printing");

		let restored = false;
		const restore = () => {
			if (restored) return;
			restored = true;
			document.body.classList.remove("aqd-printing");
			$holder.remove();
			this._printing = false;
			if (was_dark) {
				this.$root.attr("data-theme", "dark");
				this.safe_render();
			}
		};
		window.addEventListener("afterprint", restore, { once: true });
		// let the images decode before the print snapshot
		setTimeout(() => {
			window.print();
			setTimeout(restore, 1000);
		}, 300);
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
			// storage unavailable; the theme still applies for this visit
		}
		this.$root.attr("data-theme", this.theme);
		this.update_theme_button();
		if (this.data) this.render(); // charts read colours at draw time
	}

	update_theme_button() {
		const dark = this.theme === "dark";
		this.$root.find("[data-action=theme]")
			.html(dark ? aqiq_dashboards.ICONS.sun : aqiq_dashboards.ICONS.moon)
			.attr("title", dark ? __("Switch to light mode") : __("Switch to dark mode"));
	}

	/** Theme colours read from CSS variables, so charts follow light / dark. */
	c(name) {
		return getComputedStyle(this.$root[0]).getPropertyValue(`--aqd-${name}`).trim();
	}

	palette() {
		return ["blue", "navy", "green", "blue-2", "slate", "blue-3", "green-2", "amber"].map((n) => this.c(n));
	}

	// ---------- formatting ----------

	esc(v) {
		return frappe.utils.escape_html(v == null ? "" : String(v));
	}

	money(v) {
		return format_currency(v || 0, this.data.currency, 0);
	}

	/** Money in a given currency, e.g. a USD bank account. */
	money_in(v, currency, decimals = 2) {
		return format_currency(v || 0, currency, decimals);
	}

	/** Per-currency totals for a tile foot: "KES 1.2M · USD 15.4K". Empty when there is only
	 * the company currency, so single-currency companies see no change. */
	currency_breakdown(totals) {
		const list = totals || [];
		if (!list.length || (list.length === 1 && list[0].is_company_currency)) return "";
		return list.map((c) => `<b>${this.esc(c.currency)}</b> ${this.short(c.balance, false)}`).join(" · ");
	}

	/** Compact money for tiles and axes: 1.2M, 845K. */
	short(v, with_currency = true) {
		const a = Math.abs(v || 0);
		const s = v < 0 ? "-" : "";
		let n = a;
		let u = "";
		if (a >= 1e9) [n, u] = [a / 1e9, "B"];
		else if (a >= 1e6) [n, u] = [a / 1e6, "M"];
		else if (a >= 1e4) [n, u] = [a / 1e3, "K"];
		const num = u ? `${n >= 100 ? n.toFixed(0) : n.toFixed(1)}${u}` : format_number(a, null, 0);
		return with_currency ? `${s}${this.symbol()} ${num}` : `${s}${num}`;
	}

	symbol() {
		if (!this._symbol) {
			const c = this.data && this.data.currency;
			this._symbol = (c && frappe.boot.currency_symbols && frappe.boot.currency_symbols[c])
				|| (c && locals.Currency && locals.Currency[c] && locals.Currency[c].symbol) || c || "";
		}
		return this._symbol;
	}

	qty(v) {
		return format_number(v || 0, null, flt(v) % 1 ? 2 : 0);
	}

	pct(v) {
		return v == null ? "—" : `${flt(v, 1).toFixed(1)}%`;
	}

	date(v) {
		return v ? frappe.datetime.str_to_user(v) : "";
	}

	link(doctype, name, label) {
		if (!name) return "";
		return `<a href="/app/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}" title="${this.esc(name)}">${this.esc(label || name)}</a>`;
	}

	item_label(r) {
		return this.link("Item", r.item_code, r.item_name || r.item_code);
	}

	delta(curr, prev, higher_is_good = true) {
		if (!prev) return `<span class="aqd-delta flat">—</span>${__("nothing to compare")} ${this.compare_label().replace(/^vs /, "")}`;
		const change = ((curr - prev) / Math.abs(prev)) * 100;
		const up = change >= 0;
		const cls = Math.abs(change) < 0.05 ? "flat" : up === higher_is_good ? "good" : "bad";
		return `<span class="aqd-delta ${cls}">${up ? "▲" : "▼"} ${Math.abs(change).toFixed(1)}%</span>${this.compare_label()}`;
	}

	empty(msg) {
		return `<div class="aqd-empty">${msg || __("Nothing to show for this period")}</div>`;
	}

	// ---------- layout blocks ----------

	card(key, title, sub, { chart = false, actions = "", height = 300, cls = "", trend = false } = {}) {
		const body = chart
			? `<div class="aqd-chart" style="height:${height}px"><canvas data-chart="${key}"></canvas></div><div data-legend="${key}"></div>`
			: `<div data-section="${key}"></div>`;
		return `
			<div class="aqd-card ${cls}">
				<div class="aqd-card-head">
					<div>
						<div class="aqd-title">${title}</div>
						${sub ? `<div class="aqd-sub" data-sub="${key}" ${trend ? `data-trend-sub="${this.esc(sub)}"` : ""}>${sub}</div>` : ""}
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

	// ---------- KPI tiles ----------

	/** cards: [{ label, value, foot, tone, spark: [numbers], title }] */
	kpis(cards) {
		this.$root.find(".aqd-kpis").html(cards.map((c) => `
			<div class="aqd-kpi aqd-tone-${c.tone || "blue"}">
				<div class="aqd-kpi-label">${c.label}</div>
				<div class="aqd-kpi-value" title="${this.esc(c.title || "")}">${c.value}</div>
				<div class="aqd-kpi-foot">${c.foot || ""}</div>
				${c.spark ? this.sparkline(c.spark) : ""}
			</div>`).join(""));
		this.fit(".aqd-kpi-value");
	}

	sparkline(values) {
		const v = (values || []).map((x) => flt(x));
		if (v.length < 2 || !v.some((x) => x !== 0)) return "";
		const w = 120, h = 34;
		const max = Math.max(...v), min = Math.min(...v, 0);
		const span = max - min || 1;
		const pts = v.map((x, i) => [(i / (v.length - 1)) * w, h - ((x - min) / span) * (h - 4) - 2]);
		const line = pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("");
		const area = `${line}L${w},${h}L0,${h}Z`;
		return `<svg class="aqd-spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
			<path d="${area}" class="area"/><path d="${line}" class="line"/></svg>`;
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

	// ---------- Chart.js ----------

	_chart(key, config) {
		const canvas = this.$root.find(`canvas[data-chart="${key}"]`)[0];
		if (!canvas || !window.Chart) return null; // drawn once Chart.js has loaded
		if (this.charts[key]) this.charts[key].destroy();
		$(canvas).parent().find(".aqd-empty").remove();
		$(canvas).show();

		Chart.defaults.font.family = "Montserrat, sans-serif";
		Chart.defaults.font.size = 11;
		Chart.defaults.color = this.c("muted");

		if (this._printing) config.options = Object.assign({}, config.options, { animation: false });
		this.charts[key] = new Chart(canvas, config);
		return this.charts[key];
	}

	_no_data(key, msg) {
		const canvas = this.$root.find(`canvas[data-chart="${key}"]`);
		if (this.charts[key]) {
			this.charts[key].destroy();
			delete this.charts[key];
		}
		canvas.hide().parent().find(".aqd-empty").remove();
		canvas.parent().append(this.empty(msg));
		this.$root.find(`[data-legend="${key}"]`).empty();
	}

	_tooltip(format) {
		return {
			backgroundColor: this.c("tooltip"),
			titleColor: "#fff",
			bodyColor: "#e8ecf3",
			padding: 10,
			cornerRadius: 8,
			boxPadding: 4,
			callbacks: {
				label: (ctx) => ` ${ctx.dataset.label || ctx.label}: ${format(ctx.parsed.y ?? ctx.parsed.x ?? ctx.parsed)}`,
			},
		};
	}

	/** Bars and lines over time. series: [{ label, data, type: "bar"|"line", color, dashed }] */
	combo(key, labels, series, { empty_message, stacked = false, format } = {}) {
		if (!series.some((s) => (s.data || []).some((v) => flt(v) !== 0))) return this._no_data(key, empty_message);
		const fmt = format || ((v) => this.money(v));
		const grid = this.c("grid");
		this._chart(key, {
			data: {
				labels,
				datasets: series.map((s, i) => ({
					type: s.type || "bar",
					label: s.label,
					data: s.data,
					order: s.type === "line" ? 0 : 1,
					backgroundColor: s.type === "line" ? s.color : s.color,
					borderColor: s.color,
					borderWidth: s.type === "line" ? 2.5 : 0,
					borderRadius: s.type === "line" ? 0 : 5,
					borderDash: s.dashed ? [5, 4] : [],
					pointRadius: s.type === "line" ? 3 : 0,
					pointHoverRadius: 5,
					pointBackgroundColor: this.c("card"),
					tension: 0.35,
					maxBarThickness: 34,
					stack: stacked && s.type !== "line" ? "s" : `s${i}`,
					yAxisID: s.axis || "y",
				})),
			},
			options: {
				maintainAspectRatio: false,
				interaction: { mode: "index", intersect: false },
				plugins: {
					legend: { position: "bottom", align: "start", labels: { usePointStyle: true, pointStyle: "rectRounded", boxWidth: 10, padding: 16 } },
					tooltip: this._tooltip(fmt),
				},
				scales: {
					x: { stacked, grid: { display: false }, border: { color: grid }, ticks: { maxRotation: 0, autoSkipPadding: 12 } },
					y: {
						stacked, beginAtZero: true, grid: { color: grid }, border: { display: false },
						ticks: { callback: (v) => this.short(v, false), maxTicksLimit: 6 },
					},
				},
			},
		});
	}

	/** Ranked horizontal bars. rows -> label(r), value(r); click(r) opens a record. */
	hbar(key, rows, { label, value, color, colors, format, click, empty_message, sub } = {}) {
		if (!rows || !rows.length) return this._no_data(key, empty_message);
		const fmt = format || ((v) => this.money(v));
		const labels = rows.map((r) => {
			const l = String(label(r) || "");
			return l.length > 28 ? `${l.slice(0, 27)}…` : l;
		});
		const data = rows.map((r) => flt(value(r)));
		const col = color || this.c("blue");
		const text = this.c("text");

		// canvas height follows the number of bars
		this.$root.find(`canvas[data-chart="${key}"]`).parent().css("height", `${Math.max(rows.length * 34 + 20, 120)}px`);

		this._chart(key, {
			type: "bar",
			data: { labels, datasets: [{ data, backgroundColor: colors ? rows.map(colors) : col, borderRadius: 5, barThickness: 18 }] },
			options: {
				indexAxis: "y",
				maintainAspectRatio: false,
				layout: { padding: { right: 86 } },
				onClick: click ? (_e, els) => els.length && click(rows[els[0].index]) : undefined,
				onHover: click ? (e, els) => { e.native.target.style.cursor = els.length ? "pointer" : "default"; } : undefined,
				plugins: {
					legend: { display: false },
					tooltip: Object.assign(this._tooltip(fmt), {
						callbacks: {
							title: (items) => label(rows[items[0].dataIndex]),
							label: (ctx) => ` ${fmt(ctx.parsed.x)}`,
							afterLabel: sub ? (ctx) => sub(rows[ctx.dataIndex]) : undefined,
						},
					}),
				},
				scales: {
					x: { display: false, beginAtZero: true },
					y: {
						grid: { display: false }, border: { display: false },
						ticks: { color: text, font: { weight: 600 }, padding: 6 },
						afterFit: (scale) => { scale.width += 10; },
					},
				},
			},
			plugins: [{
				id: "aqdValues",
				afterDatasetsDraw: (chart) => {
					const { ctx } = chart;
					ctx.save();
					ctx.font = "700 11px Montserrat, sans-serif";
					ctx.fillStyle = text;
					ctx.textBaseline = "middle";
					chart.getDatasetMeta(0).data.forEach((bar, i) => {
						ctx.fillText(fmt(data[i]), bar.x + 8, bar.y);
					});
					ctx.restore();
				},
			}],
		});
	}

	/** Donut with a centre total and an HTML legend showing value and share. */
	donut(key, labels, values, { format, center_label, empty_message } = {}) {
		const total = values.reduce((a, b) => a + flt(b), 0);
		if (!total) return this._no_data(key, empty_message);
		const fmt = format || ((v) => this.money(v));
		const colors = this.palette();
		const text = this.c("text");
		const muted = this.c("muted");
		const short = (v) => this.short(v);

		this._chart(key, {
			type: "doughnut",
			data: { labels, datasets: [{ data: values, backgroundColor: colors, borderColor: this.c("card"), borderWidth: 3, hoverOffset: 6 }] },
			options: {
				maintainAspectRatio: false,
				cutout: "68%",
				plugins: {
					legend: { display: false },
					tooltip: Object.assign(this._tooltip(fmt), {
						callbacks: { label: (ctx) => ` ${ctx.label}: ${fmt(ctx.parsed)} (${((ctx.parsed / total) * 100).toFixed(1)}%)` },
					}),
				},
			},
			plugins: [{
				id: "aqdCenter",
				afterDraw: (chart) => {
					const { ctx, chartArea: a } = chart;
					const x = (a.left + a.right) / 2, y = (a.top + a.bottom) / 2;
					ctx.save();
					ctx.textAlign = "center";
					ctx.fillStyle = muted;
					ctx.font = "600 10px Montserrat, sans-serif";
					ctx.fillText((center_label || __("Total")).toUpperCase(), x, y - 12);
					ctx.fillStyle = text;
					ctx.font = "700 17px Montserrat, sans-serif";
					ctx.fillText(short(total), x, y + 10);
					ctx.restore();
				},
			}],
		});

		this.$root.find(`[data-legend="${key}"]`).html(`<div class="aqd-legend">${labels.map((l, i) => `
			<div class="aqd-legend-row">
				<span class="dot" style="background:${colors[i % colors.length]}"></span>
				<span class="l">${this.esc(l)}</span>
				<span class="v">${this.short(values[i])}</span>
				<span class="p">${((flt(values[i]) / total) * 100).toFixed(1)}%</span>
			</div>`).join("")}</div>`);
	}

	// ---------- SVG visuals (no library) ----------

	/** Half-circle gauge. state: good | warn | bad | "" */
	gauge(value, max, state, text) {
		const r = 42, cx = 50, cy = 50;
		const frac = value == null || !max ? 0 : Math.max(0, Math.min(1, value / max));
		const arc = (f) => {
			const a = Math.PI * (1 - f);
			return `${(cx + r * Math.cos(a)).toFixed(2)},${(cy - r * Math.sin(a)).toFixed(2)}`;
		};
		return `
			<svg class="aqd-gauge ${state || ""}" viewBox="0 0 100 58">
				<path class="track" d="M${cx - r},${cy} A${r},${r} 0 0 1 ${cx + r},${cy}"/>
				${frac > 0 ? `<path class="fill" d="M${cx - r},${cy} A${r},${r} 0 0 1 ${arc(frac)}"/>` : ""}
				<text x="50" y="48" text-anchor="middle" class="val">${text}</text>
			</svg>`;
	}

	/** Gauge tiles: [{ label, value, max, text, hint, state }] */
	gauges(key, tiles, { cols } = {}) {
		this.section(key).html(`<div class="aqd-gauges ${cols ? `cols-${cols}` : ""}">${tiles.map((t) => `
			<div class="aqd-gauge-tile ${t.state || ""}">
				${this.gauge(t.value, t.max, t.state, t.text)}
				<div class="aqd-gauge-label">${t.label}</div>
				<div class="aqd-gauge-hint">${t.hint || ""}</div>
			</div>`).join("")}</div>`);
	}

	/** Working-capital gauges from the accounting ratios payload. */
	ratio_tiles(r, extra = []) {
		const days = (v) => (v == null ? "—" : `${format_number(v, null, 0)}d`);
		const lower = (v, good, warn) => (v == null ? "" : v <= good ? "good" : v <= warn ? "warn" : "bad");
		const higher = (v, good, warn) => (v == null ? "" : v >= good ? "good" : v >= warn ? "warn" : "bad");
		return [
			{ label: __("Days Sales Outstanding"), value: r.dso, max: 120, text: days(r.dso), hint: __("Days customers take to pay"), state: lower(r.dso, 30, 60) },
			{
				label: __("Days Payables Outstanding"), value: r.dpo, max: 120, text: days(r.dpo), hint: __("Days we take to pay"),
				state: r.dpo == null || r.dso == null ? "" : r.dpo >= r.dso ? "good" : "warn",
			},
			{ label: __("Collection Rate"), value: r.collection_rate, max: 100, text: this.pct(r.collection_rate), hint: __("Collected ÷ billed"), state: higher(r.collection_rate, 90, 70) },
			{ label: __("Overdue Receivables"), value: r.overdue_share, max: 100, text: this.pct(r.overdue_share), hint: __("Share past due"), state: lower(r.overdue_share, 20, 40) },
			...extra,
		];
	}

	/** Segmented ageing bar plus bucket figures. buckets: [{ key, label, amount, share }] */
	aging(key, buckets, total) {
		if (!total) return this.section(key).html(this.empty(__("Nothing outstanding")));
		const tone = { current: "green", d30: "blue", d60: "amber", d90: "orange", d90p: "red" };
		// buckets age open invoices only; unallocated credits / advances reduce the net total
		const gross = buckets.reduce((a, b) => a + flt(b.amount), 0);
		const credits = gross - flt(total);
		const head = credits > 1
			? `<span>${this.short(gross)}</span> ${__("open invoices")} · ${__("less {0} unallocated credits", [this.short(credits)])} · ${__("net {0}", [this.short(total)])}`
			: `<span>${this.short(total)}</span> ${__("outstanding")}`;
		this.section(key).html(`
			<div class="aqd-aging-total">${head}</div>
			<div class="aqd-segbar">${buckets.filter((b) => b.amount > 0).map((b) =>
				`<span class="t-${tone[b.key]}" style="flex:${b.share}" title="${__(b.label)}: ${this.money(b.amount)}"></span>`).join("")}</div>
			<div class="aqd-aging">${buckets.map((b) => `
				<div class="aqd-aging-cell">
					<div class="l"><i class="t-${tone[b.key]}"></i>${__(b.label)}</div>
					<div class="v">${this.short(b.amount)}</div>
					<div class="p">${this.pct(b.share)}</div>
				</div>`).join("")}
			</div>`);
	}

	/** Calendar heatmap of daily values (last 53 weeks within the range). series: { 'YYYY-MM-DD': value } */
	calendar(key, series, to_date) {
		const end = frappe.datetime.str_to_obj(to_date);
		const start = new Date(end);
		start.setDate(start.getDate() - 7 * 52 - end.getDay());
		const max = Math.max(0, ...Object.values(series).map((v) => flt(v)));
		if (!max) return this.section(key).html(this.empty(__("No daily activity in this period")));

		const pad = (n) => String(n).padStart(2, "0");
		const weeks = [];
		const months = [];
		const d = new Date(start);
		let week = [];
		while (d <= end) {
			const k = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
			const v = flt(series[k]);
			const lvl = v <= 0 ? 0 : Math.min(4, Math.ceil((v / max) * 4));
			week.push(`<i class="l${lvl}" title="${this.date(k)}: ${this.money(v)}"></i>`);
			if (d.getDate() === 1) months.push([weeks.length, d.toLocaleString(undefined, { month: "short" })]);
			if (d.getDay() === 6) {
				weeks.push(week);
				week = [];
			}
			d.setDate(d.getDate() + 1);
		}
		if (week.length) weeks.push(week);

		this.section(key).html(`
			<div class="aqd-cal-wrap">
				<div class="aqd-cal-months" style="grid-template-columns:repeat(${weeks.length},1fr)">
					${months.map(([w, m]) => `<span style="grid-column:${w + 1}">${m}</span>`).join("")}
				</div>
				<div class="aqd-cal" style="grid-template-columns:repeat(${weeks.length},1fr)">
					${weeks.map((w) => `<div class="wk">${w.join("")}</div>`).join("")}
				</div>
				<div class="aqd-cal-key">${__("Less")} <i class="l0"></i><i class="l1"></i><i class="l2"></i><i class="l3"></i><i class="l4"></i> ${__("More")}</div>
			</div>`);
	}

	// ---------- tables ----------

	/** columns: [{ label, num, clip, html: (row) => string }] */
	table(key, columns, rows, { row_class, empty_message } = {}) {
		if (!rows || !rows.length) return this.section(key).html(this.empty(empty_message));
		this.section(key).html(`
			<div class="aqd-table-wrap"><table class="aqd-table">
				<thead><tr>${columns.map((c) => `<th class="${c.num ? "num" : ""}">${c.label}</th>`).join("")}</tr></thead>
				<tbody>${rows.map((r, i) => `
					<tr class="${row_class ? row_class(r) : ""}">${columns.map((c) =>
						`<td class="${c.num ? "num" : ""} ${c.clip ? "clip" : ""}">${c.html(r, i)}</td>`).join("")}</tr>`).join("")}
				</tbody>
			</table></div>`);
	}

	/** Inline bar for table cells. */
	bar(value, max, tone = "") {
		const w = max ? Math.min(100, (Math.abs(flt(value)) / max) * 100) : 0;
		return `<div class="aqd-bar ${tone}"><span style="width:${w}%"></span></div>`;
	}

	/** Leaderboard of invoice owners: avatar, full name, email, sales with inline bar. */
	sales_team(key, rows, { compact = false } = {}) {
		const max = Math.max(0, ...(rows || []).map((r) => flt(r.amount)));
		const person = (r) => `
			<div class="aqd-person">
				${frappe.avatar(r.user, "avatar-small")}
				<div class="aqd-person-text">
					<div class="aqd-person-name">${this.esc(r.full_name)}</div>
					<div class="aqd-small">${this.esc(r.email)}</div>
				</div>
			</div>`;
		const sales = (r) => `<b>${compact ? this.short(r.amount) : this.money(r.amount)}</b>${this.bar(r.amount, max, "green")}`;

		const columns = compact
			? [
				{ label: __("Sales Person"), html: person },
				{ label: __("Sales"), num: true, html: sales },
				{ label: __("Share"), num: true, html: (r) => this.pct(r.share) },
			]
			: [
				{ label: "#", html: (_r, i) => `<span class="aqd-rank-no">${i + 1}</span>` },
				{ label: __("Sales Person"), html: person },
				{ label: __("Sales (Incl. VAT)"), num: true, html: sales },
				{ label: __("Share"), num: true, html: (r) => this.pct(r.share) },
				{ label: __("Invoices"), num: true, html: (r) => r.invoices },
				{ label: __("Customers"), num: true, html: (r) => r.customers },
				{ label: __("Avg Invoice"), num: true, html: (r) => this.money(r.avg_invoice) },
				{ label: __("Returns"), num: true, html: (r) => (flt(r.returns) ? `<span class="aqd-neg">${this.money(r.returns)}</span>` : "—") },
			];
		this.table(key, columns, rows, { empty_message: __("No sales in this period") });
	}

	go_to(doctype, name) {
		frappe.set_route("Form", doctype, name);
	}
};
