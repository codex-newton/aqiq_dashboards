// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt

frappe.pages["stock-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Stock Dashboard"),
		single_column: true,
	});
	wrapper.dashboard = new StockDashboard(page);
};

frappe.pages["stock-dashboard"].on_page_show = function (wrapper) {
	wrapper.dashboard && wrapper.dashboard.refresh();
};

class StockDashboard extends aqiq_dashboards.Dashboard {
	constructor(page) {
		super(page, {
			title: __("Stock Management"),
			method: "aqiq_dashboards.api.stock.get_dashboard_data",
			filters: [
				{ fieldname: "warehouse", label: __("Warehouse"), fieldtype: "Link", options: "Warehouse" },
				{ fieldname: "item_group", label: __("Item Group"), fieldtype: "Link", options: "Item Group" },
			],
		});
		this.move_mode = "issued";
		this.return_mode = "customer";
		this.on_seg("moves", (v) => {
			this.move_mode = v;
			this.render_moves();
		});
		this.on_seg("returns", (v) => {
			this.return_mode = v;
			this.render_returns();
		});
	}

	layout() {
		return `
			<div class="aqd-kpis"></div>
			${this.card("trend", __("Stock In, Out and Transfers"), __("Value moved in the period"), { chart: true })}
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("warehouses", __("Stock Value by Warehouse"), __("Current position"))}
				${this.card("groups", __("Stock Value by Item Group"), __("Current position"), { chart: true })}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("routes", __("Transfer Routes"), __("Stock moved between warehouses and branches"))}
				${this.card("transfer_items", __("Most Transferred Items"), __("Top 10 by quantity"))}
			</div>
			${this.card("transfer_recent", __("Recent Transfers"), __("Latest Material Transfer entries in the period"))}
			<div class="aqd-grid aqd-grid-1-1-1">
				${this.card("moves", __("Fast Movers"), __("Top 10 by quantity in the period"), {
					actions: this.seg("moves", [["issued", __("Issued")], ["received", __("Received")]]),
				})}
				${this.card("returns", __("Most Returned"), __("Top 10 by quantity in the period"), {
					actions: this.seg("returns", [["customer", __("From Customers")], ["supplier", __("To Suppliers")]]),
				})}
				${this.card("top_value", __("Highest Stock Value"), __("Where your money is sitting"))}
			</div>
			${this.card("reorder", __("Reorder Alerts"), __("Projected qty at or below the Item reorder level"))}
			${this.card("slow", __("Slow & Non-Moving Stock"), __("In stock now, nothing issued in the period"))}
		`;
	}

	render() {
		const d = this.data;
		const k = d.kpis;

		this.kpis([
			{ label: __("Stock Value"), value: this.money(k.stock_value), foot: __("{0} items across {1} warehouses", [k.skus, k.warehouses]) },
			{ label: __("Stock In"), value: this.money(k.stock_in), foot: this.delta(k.stock_in, k.stock_in_prev), tone: "green" },
			{ label: __("Stock Out"), value: this.money(k.stock_out), foot: this.delta(k.stock_out, k.stock_out_prev), tone: "navy" },
			{
				label: __("Transfers"), value: this.money(k.transfer_value),
				foot: `${this.delta(k.transfer_value, k.transfer_value_prev)} · ${__("{0} entries", [k.transfer_entries])}`, tone: "blue",
			},
			{
				label: __("Days of Cover"), value: k.days_cover == null ? "—" : format_number(k.days_cover, null, 0),
				foot: __("Stock value ÷ average daily issues"), tone: "navy",
			},
			{
				label: __("Below Reorder Level"), value: format_number(k.below_reorder, null, 0),
				foot: k.negative ? `<span class="aqd-neg">${__("{0} items in negative stock", [k.negative])}</span>` : __("No negative stock"),
				tone: k.below_reorder ? "red" : "green",
			},
			{ label: __("Slow-Moving Value"), value: this.money(k.slow_value), foot: __("{0} items with no issues", [k.slow_count]), tone: "amber" },
		]);

		this.chart("trend", {
			type: "bar",
			colors: this.colors(2, 1, 0),
			data: {
				labels: d.trend.labels,
				datasets: [
					{ name: __("Stock In"), values: d.trend.stock_in },
					{ name: __("Stock Out"), values: d.trend.stock_out },
					{ name: __("Transfers"), values: d.trend.transfers },
				],
			},
			barOptions: { spaceRatio: 0.3 },
			axisOptions: { xIsSeries: 1, shortenYAxisNumbers: 1, xAxisMode: "tick" },
			empty_message: __("No stock movement in this period"),
		});

		this.ranked("routes", d.transfer_routes, {
			label: (r) => `${this.esc(r.from)} <span class="aqd-muted">→</span> ${this.esc(r.to)}`,
			value: (r) => this.money(r.amount),
			sub: (r) => __("{0} entries · {1} items", [r.entries, r.items]),
			bar: (r) => r.amount,
		});

		this.ranked("transfer_items", d.transfer_items, {
			label: (r) => this.item_label(r),
			value: (r) => `${this.qty(r.qty)} ${this.esc(r.uom)}`,
			sub: (r) => `${this.money(r.amount)} · ${__("{0} entries", [r.docs])}`,
			bar: (r) => r.qty,
			tone: "navy",
		});

		this.table("transfer_recent", [
			{ label: __("Date"), html: (r) => this.date(r.posting_date) },
			{ label: __("Entry"), html: (r) => this.link("Stock Entry", r.entry) },
			{ label: __("From"), clip: true, html: (r) => this.esc(r.from) },
			{ label: __("To"), clip: true, html: (r) => this.esc(r.to) },
			{ label: __("Lines"), num: true, html: (r) => r.lines },
			{ label: __("Value"), num: true, html: (r) => `<b>${this.money(r.amount)}</b>` },
			{ label: __("By"), clip: true, html: (r) => this.esc(frappe.user.full_name(r.owner)) },
		], d.transfer_recent, { empty_message: __("No transfers between warehouses in this period") });

		this.ranked("warehouses", d.by_warehouse, {
			label: (r) => this.link("Warehouse", r.warehouse, r.warehouse_name),
			value: (r) => this.money(r.stock_value),
			sub: (r) => __("{0} items in stock", [r.skus]),
			bar: (r) => r.stock_value,
			tone: "navy",
		});

		this.chart("groups", {
			type: "donut",
			colors: this.colors(),
			data: { labels: d.by_group.labels, datasets: [{ values: d.by_group.values }] },
		});

		this.render_moves();
		this.render_returns();

		this.ranked("top_value", d.top_value, {
			label: (r) => this.item_label(r),
			value: (r) => this.money(r.stock_value),
			sub: (r) => `${this.qty(r.actual_qty)} ${this.esc(r.uom)} · ${__("{0} warehouses", [r.warehouses.length])}`,
			bar: (r) => r.stock_value,
		});

		this.table("reorder", [
			{ label: __("Item"), html: (r) => `${this.item_label(r)}<div class="aqd-small">${this.esc(r.item_code)}</div>` },
			{ label: __("Warehouse"), clip: true, html: (r) => this.esc(r.warehouse) },
			{ label: __("Actual"), num: true, html: (r) => `${this.qty(r.actual_qty)} <span class="aqd-small">${this.esc(r.uom)}</span>` },
			{ label: __("Projected"), num: true, html: (r) => `<span class="${r.projected_qty <= 0 ? "aqd-neg" : ""}">${this.qty(r.projected_qty)}</span>` },
			{ label: __("Reorder Level"), num: true, html: (r) => this.qty(r.reorder_level) },
			{ label: __("Reorder Qty"), num: true, html: (r) => `<b>${this.qty(r.reorder_qty)}</b>` },
			{
				label: __("Status"), html: (r) => r.projected_qty <= 0
					? `<span class="aqd-pill red">${__("Out of stock")}</span>`
					: `<span class="aqd-pill amber">${__("Reorder")}</span>`,
			},
		], d.reorder, { empty_message: __("Nothing below reorder level") });

		this.table("slow", [
			{ label: __("Item"), html: (r) => `${this.item_label(r)}<div class="aqd-small">${this.esc(r.item_code)}</div>` },
			{ label: __("Item Group"), clip: true, html: (r) => this.esc(r.item_group) },
			{ label: __("In Stock"), num: true, html: (r) => `${this.qty(r.actual_qty)} <span class="aqd-small">${this.esc(r.uom)}</span>` },
			{ label: __("Stock Value"), num: true, html: (r) => `<b>${this.money(r.stock_value)}</b>` },
			{
				label: __("Last Issued"), html: (r) => r.last_out
					? `${this.date(r.last_out)} <span class="aqd-small">(${__("{0} days", [frappe.datetime.get_day_diff(frappe.datetime.get_today(), r.last_out)])})</span>`
					: `<span class="aqd-pill red">${__("Never")}</span>`,
			},
		], d.slow_movers, { empty_message: __("Every item in stock moved in this period") });
	}

	render_moves() {
		if (!this.data) return;
		const issued = this.move_mode === "issued";
		this.ranked("moves", issued ? this.data.most_issued : this.data.most_received, {
			label: (r) => this.item_label(r),
			value: (r) => `${this.qty(r.qty)} ${this.esc(r.uom)}`,
			sub: (r) => `${this.money(r.amount)} · ${__("{0} documents", [r.docs])}`,
			bar: (r) => r.qty,
			tone: issued ? "" : "green",
		});
	}

	render_returns() {
		if (!this.data) return;
		const customer = this.return_mode === "customer";
		this.ranked("returns", customer ? this.data.customer_returns : this.data.supplier_returns, {
			label: (r) => this.item_label(r),
			value: (r) => `${this.qty(r.qty)} ${this.esc(r.uom)}`,
			sub: (r) => `${this.money(r.amount)} · ${__("{0} documents", [r.docs])}`,
			bar: (r) => r.qty,
			tone: "red",
		});
	}
}
