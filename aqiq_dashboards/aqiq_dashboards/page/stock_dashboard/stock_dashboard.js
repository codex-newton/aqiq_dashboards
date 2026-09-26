// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt

frappe.pages["stock-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Stock Dashboard"), single_column: true });
	wrapper.dashboard = new StockDashboard(page);
};

frappe.pages["stock-dashboard"].on_page_show = function (wrapper) {
	wrapper.dashboard && wrapper.dashboard.show();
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
			<div class="aqd-grid aqd-grid-2-1">
				${this.card("trend", __("Stock In, Out and Transfers"), __("Value moved in the period"), { chart: true, height: 320 })}
				${this.card("groups", __("Stock Value by Item Group"), __("Current position"), { chart: true, height: 200 })}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("warehouses", __("Stock Value by Warehouse"), __("Current position per branch / store"), { chart: true })}
				${this.card("top_value", __("Highest Stock Value"), __("Where your money is sitting"), { chart: true })}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("moves", __("Fast Movers"), __("Top 10 by quantity in the period"), {
					chart: true, actions: this.seg("moves", [["issued", __("Issued")], ["received", __("Received")]]),
				})}
				${this.card("returns", __("Most Returned"), __("Top 10 by quantity in the period"), {
					chart: true, actions: this.seg("returns", [["customer", __("From Customers")], ["supplier", __("To Suppliers")]]),
				})}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("routes", __("Transfer Routes"), __("Stock moved between warehouses and branches"), { chart: true })}
				${this.card("transfer_items", __("Most Transferred Items"), __("Top 10 by quantity"), { chart: true })}
			</div>
			${this.card("transfer_recent", __("Recent Transfers"), __("Latest Material Transfer entries in the period"))}
			${this.card("reorder", __("Reorder Alerts"), __("Projected qty at or below the Item reorder level"))}
			${this.card("slow", __("Slow & Non-Moving Stock"), __("In stock now, nothing issued in the period"))}
		`;
	}

	render() {
		const d = this.data;
		const k = d.kpis;

		this.kpis([
			{ label: __("Stock Value"), value: this.short(k.stock_value), title: this.money(k.stock_value), foot: __("{0} items · {1} warehouses", [k.skus, k.warehouses]), tone: "blue" },
			{ label: __("Stock In"), value: this.short(k.stock_in), title: this.money(k.stock_in), foot: this.delta(k.stock_in, k.stock_in_prev), tone: "green", spark: d.trend.stock_in },
			{ label: __("Stock Out"), value: this.short(k.stock_out), title: this.money(k.stock_out), foot: this.delta(k.stock_out, k.stock_out_prev), tone: "navy", spark: d.trend.stock_out },
			{
				label: __("Transfers"), value: this.short(k.transfer_value), title: this.money(k.transfer_value),
				foot: `${this.delta(k.transfer_value, k.transfer_value_prev)} · ${__("{0} entries", [k.transfer_entries])}`,
				tone: "blue", spark: d.trend.transfers,
			},
			{
				label: __("Days of Cover"), value: k.days_cover == null ? "—" : format_number(k.days_cover, null, 0),
				foot: __("Stock value ÷ average daily issues"), tone: "navy",
			},
			{
				label: __("Below Reorder Level"), value: format_number(k.below_reorder, null, 0),
				foot: k.out_of_stock ? `<span class="aqd-neg">${__("{0} out of stock", [k.out_of_stock])}</span>` : __("None out of stock"),
				tone: k.below_reorder ? "red" : "green",
			},
			{ label: __("Slow-Moving Value"), value: this.short(k.slow_value), title: this.money(k.slow_value), foot: __("{0} items with no issues", [k.slow_count]), tone: "amber" },
			{
				label: __("Negative Stock"), value: format_number(k.negative, null, 0),
				foot: k.negative ? __("items to correct") : __("All balances healthy"), tone: k.negative ? "red" : "green",
			},
		]);

		this.combo("trend", d.trend.labels, [
			{ label: __("Stock In"), data: d.trend.stock_in, color: this.c("green") },
			{ label: __("Stock Out"), data: d.trend.stock_out, color: this.c("navy") },
			{ label: __("Transfers"), data: d.trend.transfers, type: "line", color: this.c("blue") },
		], { empty_message: __("No stock movement in this period") });

		this.donut("groups", d.by_group.labels, d.by_group.values, { center_label: __("Stock value") });

		this.hbar("warehouses", d.by_warehouse, {
			label: (r) => r.warehouse_name || r.warehouse, value: (r) => r.stock_value, color: this.c("navy"),
			format: (v) => this.short(v), click: (r) => this.go_to("Warehouse", r.warehouse),
			sub: (r) => `${r.skus} items in stock`,
		});
		this.hbar("top_value", d.top_value, {
			label: (r) => r.item_name || r.item_code, value: (r) => r.stock_value, color: this.c("blue"),
			format: (v) => this.short(v), click: (r) => this.go_to("Item", r.item_code),
			sub: (r) => `${this.qty(r.actual_qty)} ${r.uom || ""} · ${r.warehouses} warehouses`,
		});

		this.render_moves();
		this.render_returns();

		this.hbar("routes", d.transfer_routes, {
			label: (r) => `${r.from} → ${r.to}`, value: (r) => r.amount, color: this.c("blue-2"),
			format: (v) => this.short(v), sub: (r) => `${r.entries} entries · ${r.items} items`,
			empty_message: __("No transfers between warehouses in this period"),
		});
		this.hbar("transfer_items", d.transfer_items, {
			label: (r) => r.item_name || r.item_code, value: (r) => r.qty, color: this.c("navy"),
			format: (v) => this.qty(v), click: (r) => this.go_to("Item", r.item_code),
			sub: (r) => `${this.money(r.amount)} · ${r.docs} entries`,
			empty_message: __("No transfers between warehouses in this period"),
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

		this.table("reorder", [
			{ label: __("Item"), html: (r) => `${this.item_label(r)}<div class="aqd-small">${this.esc(r.item_code)}</div>` },
			{ label: __("Warehouse"), clip: true, html: (r) => this.esc(r.warehouse) },
			{
				label: __("Projected vs Level"), num: true, html: (r) =>
					`<span class="${r.projected_qty <= 0 ? "aqd-neg" : ""}">${this.qty(r.projected_qty)}</span> / ${this.qty(r.reorder_level)} <span class="aqd-small">${this.esc(r.uom)}</span>${this.bar(Math.max(r.projected_qty, 0), r.reorder_level, r.projected_qty <= 0 ? "red" : "")}`,
			},
			{ label: __("Actual"), num: true, html: (r) => this.qty(r.actual_qty) },
			{ label: __("Reorder Qty"), num: true, html: (r) => `<b>${this.qty(r.reorder_qty)}</b>` },
			{
				label: __("Status"), html: (r) => r.projected_qty <= 0
					? `<span class="aqd-pill red">${__("Out of stock")}</span>` : `<span class="aqd-pill amber">${__("Reorder")}</span>`,
			},
		], d.reorder, { empty_message: __("Nothing below reorder level") });

		const max_slow = Math.max(0, ...d.slow_movers.map((r) => flt(r.stock_value)));
		const today = frappe.datetime.get_today();
		this.table("slow", [
			{ label: __("Item"), html: (r) => `${this.item_label(r)}<div class="aqd-small">${this.esc(r.item_code)}</div>` },
			{ label: __("Item Group"), clip: true, html: (r) => this.esc(r.item_group) },
			{ label: __("In Stock"), num: true, html: (r) => `${this.qty(r.actual_qty)} <span class="aqd-small">${this.esc(r.uom)}</span>` },
			{ label: __("Stock Value"), num: true, html: (r) => `<b>${this.money(r.stock_value)}</b>${this.bar(r.stock_value, max_slow, "red")}` },
			{
				label: __("Last Issued"), html: (r) => r.last_out
					? `${this.date(r.last_out)} <span class="aqd-small">(${__("{0} days", [frappe.datetime.get_day_diff(today, r.last_out)])})</span>`
					: `<span class="aqd-pill red">${__("Never")}</span>`,
			},
		], d.slow_movers, { empty_message: __("Every item in stock moved in this period") });
	}

	render_moves() {
		if (!this.data) return;
		const issued = this.move_mode === "issued";
		this.hbar("moves", issued ? this.data.most_issued : this.data.most_received, {
			label: (r) => r.item_name || r.item_code, value: (r) => r.qty,
			color: issued ? this.c("blue") : this.c("green"), format: (v) => this.qty(v),
			click: (r) => this.go_to("Item", r.item_code),
			sub: (r) => `${r.uom || ""} · ${this.money(r.amount)} · ${r.docs} documents`,
		});
	}

	render_returns() {
		if (!this.data) return;
		const customer = this.return_mode === "customer";
		this.hbar("returns", customer ? this.data.customer_returns : this.data.supplier_returns, {
			label: (r) => r.item_name || r.item_code, value: (r) => r.qty, color: this.c("red"), format: (v) => this.qty(v),
			click: (r) => this.go_to("Item", r.item_code),
			sub: (r) => `${r.uom || ""} · ${this.money(r.amount)} · ${r.docs} documents`,
			empty_message: __("No returns in this period"),
		});
	}
}
