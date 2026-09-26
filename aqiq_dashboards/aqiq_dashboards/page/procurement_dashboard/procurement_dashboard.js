// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt

frappe.pages["procurement-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Procurement Dashboard"),
		single_column: true,
	});
	wrapper.dashboard = new ProcurementDashboard(page);
};

frappe.pages["procurement-dashboard"].on_page_show = function (wrapper) {
	wrapper.dashboard && wrapper.dashboard.refresh();
};

class ProcurementDashboard extends aqiq_dashboards.Dashboard {
	constructor(page) {
		super(page, {
			title: __("Procurement / Purchases"),
			method: "aqiq_dashboards.api.procurement.get_dashboard_data",
			filters: [
				{ fieldname: "supplier", label: __("Supplier"), fieldtype: "Link", options: "Supplier" },
				{ fieldname: "item_group", label: __("Item Group"), fieldtype: "Link", options: "Item Group" },
			],
		});
		this.item_mode = "value";
		this.price_mode = "up";
		this.page.set_primary_action(__("Open Register"), () => this.open_register(), "list");
		this.on_seg("items", (v) => {
			this.item_mode = v;
			this.render_top_items();
		});
		this.on_seg("prices", (v) => {
			this.price_mode = v;
			this.render_prices();
		});
		this.$root.on("click", "[data-action=register]", () => this.open_register());
	}

	layout() {
		return `
			<div class="aqd-kpis"></div>
			${this.card("trend", __("Purchases vs Returns"), __("Amounts inclusive of VAT, by received date"), { chart: true })}
			<div class="aqd-grid aqd-grid-2-1">
				${this.card("top_items", __("Most Procured Items"), __("Top 10 in the period"), {
					actions: this.seg("items", [["value", __("By Value")], ["qty", __("By Qty")]]),
				})}
				${this.card("groups", __("Spend by Item Group"), __("Share of purchases"), { chart: true })}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("suppliers", __("Top Suppliers"), __("Highest procured from"))}
				${this.card("returned", __("Most Returned Items"), __("Debit notes in the period"))}
			</div>
			${this.card("prices", __("Purchase Price Changes"), __("Average cost per stock unit vs the previous period, ranked by cost impact"), {
				actions: this.seg("prices", [["up", __("Increases")], ["down", __("Decreases")]]),
			})}
			${this.card("open_orders", __("Items on Order"), __("Open Purchase Orders awaiting receipt (all dates)"))}
			${this.card("register", __("Procurement Register"), " ", {
				actions: `<button class="aqd-btn" data-action="register">${__("View full register")}</button>`,
			})}
		`;
	}

	render() {
		const d = this.data;
		const k = d.kpis;

		this.kpis([
			{ label: __("Total Purchases"), value: this.money(k.total), foot: this.delta(k.total, k.total_prev, false) },
			{ label: __("Purchase Invoices"), value: format_number(k.invoices, null, 0), foot: this.delta(k.invoices, k.invoices_prev), tone: "navy" },
			{ label: __("Avg Invoice Value"), value: this.money(k.avg_invoice), foot: __("{0} suppliers · {1} items", [k.suppliers, k.items]), tone: "navy" },
			{ label: __("VAT on Purchases"), value: this.money(k.vat), foot: __("Net {0}", [this.money(k.net)]), tone: "blue" },
			{ label: __("Returns"), value: this.money(k.returns), foot: __("{0} of purchases", [this.pct(k.return_rate)]), tone: "red" },
			{ label: __("Payable Outstanding"), value: this.money(k.payable), foot: __("{0} unpaid invoices · all dates", [k.payable_count]), tone: "green" },
		]);

		this.chart("trend", {
			type: "axis-mixed",
			colors: this.colors(0, 4),
			data: {
				labels: d.trend.labels,
				datasets: [
					{ name: __("Purchases"), values: d.trend.purchases, chartType: "bar" },
					{ name: __("Returns"), values: d.trend.returns, chartType: "line" },
				],
			},
			barOptions: { spaceRatio: 0.45 },
			lineOptions: { dotSize: 4, regionFill: 0 },
			axisOptions: { xIsSeries: 1, shortenYAxisNumbers: 1, xAxisMode: "tick" },
			empty_message: __("No purchases in this period"),
		});

		this.chart("groups", {
			type: "donut",
			colors: this.colors(),
			data: { labels: d.item_groups.labels, datasets: [{ values: d.item_groups.values }] },
		});

		this.render_top_items();
		this.render_prices();

		this.ranked("suppliers", d.top_suppliers, {
			label: (r) => this.link("Supplier", r.supplier, r.supplier_name),
			value: (r) => this.money(r.amount),
			sub: (r) => `${this.pct(r.share)} ${__("of spend")} · ${__("{0} invoices", [r.invoices])} · ${__("{0} items", [r.items])}`,
			bar: (r) => r.amount,
			tone: "navy",
		});

		this.ranked("returned", d.top_returned, {
			label: (r) => this.item_label(r),
			value: (r) => `<span class="aqd-neg">${this.money(r.amount)}</span>`,
			sub: (r) => `${this.qty(r.qty)} ${this.esc(r.uom)} · ${__("{0} debit notes", [r.docs])}`,
			bar: (r) => r.amount,
			tone: "red",
		});

		const today = frappe.datetime.get_today();
		this.table("open_orders", [
			{ label: __("Item"), html: (r) => `${this.item_label(r)}<div class="aqd-small">${this.esc(r.item_code)}</div>` },
			{ label: __("Orders"), num: true, html: (r) => r.orders },
			{ label: __("Ordered"), num: true, html: (r) => `${this.qty(r.ordered_qty)} <span class="aqd-small">${this.esc(r.uom)}</span>` },
			{
				label: __("Received"), num: true, html: (r) => {
					const p = r.ordered_qty ? (r.received_qty / r.ordered_qty) * 100 : 0;
					return `${this.qty(r.received_qty)}<div class="aqd-bar aqd-bar-sm green"><span style="width:${p}%"></span></div>`;
				},
			},
			{ label: __("Pending"), num: true, html: (r) => `<b>${this.qty(r.pending_qty)}</b>` },
			{ label: __("Pending Value"), num: true, html: (r) => this.money(r.pending_value) },
			{
				label: __("Next Due"), html: (r) => `${this.date(r.next_due)}${r.next_due && r.next_due < today
					? `<span class="aqd-pill red">${__("{0} overdue", [r.overdue_lines])}</span>` : ""}`,
			},
		], d.open_orders, { empty_message: __("No open purchase orders") });

		const reg = d.register;
		this.$root.find('[data-sub="register"]').text(reg.total_rows > reg.rows.length
			? __("Latest {0} of {1} lines", [reg.rows.length, reg.total_rows])
			: __("{0} lines", [reg.total_rows]));

		this.table("register", [
			{ label: __("Received"), html: (r) => this.date(r.received_date) },
			{
				label: __("Purch Inv No"), html: (r) => `${this.link("Purchase Invoice", r.purchase_invoice)}${r.is_return
					? `<span class="aqd-pill red">${__("Return")}</span>` : ""}`,
			},
			{ label: __("Supplier"), clip: true, html: (r) => this.esc(r.supplier) },
			{ label: __("Item Code"), html: (r) => this.esc(r.item_code) },
			{ label: __("Item"), clip: true, html: (r) => this.esc(r.item_name) },
			{ label: __("Qty"), num: true, html: (r) => `${this.qty(r.qty)} <span class="aqd-small">${this.esc(r.uom)}</span>` },
			{ label: __("Amount (Incl. VAT)"), num: true, html: (r) => `<b>${this.money(r.gross_amount)}</b>` },
		], reg.rows, { row_class: (r) => (r.is_return ? "is-return" : ""), empty_message: __("No purchase invoices in this period") });
	}

	render_prices() {
		if (!this.data) return;
		const up = this.price_mode === "up";
		this.table("prices", [
			{ label: __("Item"), html: (r) => `${this.item_label(r)}<div class="aqd-small">${this.esc(r.item_code)}</div>` },
			{ label: __("Previous Avg"), num: true, html: (r) => `${format_currency(r.prev_rate, this.data.currency)} <span class="aqd-small">/ ${this.esc(r.uom)}</span>` },
			{ label: __("Current Avg"), num: true, html: (r) => `<b>${format_currency(r.rate, this.data.currency)}</b>` },
			{
				label: __("Change"), num: true, html: (r) =>
					`<span class="aqd-pill ${r.change > 0 ? "red" : "green"}">${r.change > 0 ? "▲" : "▼"} ${Math.abs(r.change).toFixed(1)}%</span>`,
			},
			{ label: __("Qty Bought"), num: true, html: (r) => this.qty(r.qty) },
			{
				label: __("Cost Impact"), num: true, html: (r) =>
					`<span class="${r.impact > 0 ? "aqd-neg" : "aqd-pos"}">${r.impact > 0 ? "+" : "−"}${this.money(Math.abs(r.impact))}</span>`,
			},
		], up ? this.data.price_changes.up : this.data.price_changes.down, {
			empty_message: up ? __("No price increases on items bought in both periods") : __("No price decreases on items bought in both periods"),
		});
	}

	render_top_items() {
		if (!this.data) return;
		const by_qty = this.item_mode === "qty";
		this.ranked("top_items", by_qty ? this.data.top_items_qty : this.data.top_items_value, {
			label: (r) => this.item_label(r),
			value: (r) => (by_qty ? `${this.qty(r.qty)} ${this.esc(r.uom)}` : this.money(r.amount)),
			sub: (r) => `${this.esc(r.item_code)} · ${__("{0} invoices", [r.docs])} · ${by_qty
				? this.money(r.amount) : `${this.qty(r.qty)} ${this.esc(r.uom)}`}`,
			bar: (r) => (by_qty ? r.qty : r.amount),
		});
	}

	open_register() {
		const f = this.get_filters();
		frappe.route_options = {
			company: f.company,
			from_date: f.from_date,
			to_date: f.to_date,
			supplier: f.supplier || undefined,
			item_group: f.item_group || undefined,
		};
		frappe.set_route("query-report", "Procurement Register");
	}
}
