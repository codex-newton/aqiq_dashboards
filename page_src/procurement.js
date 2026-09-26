// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt

frappe.pages["procurement-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Procurement Dashboard"), single_column: true });
	wrapper.dashboard = new ProcurementDashboard(page);
};

frappe.pages["procurement-dashboard"].on_page_show = function (wrapper) {
	wrapper.dashboard && wrapper.dashboard.show();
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

		const dv = d.delivery;
		this.gauges("delivery_rate", [{
			label: __("On-Time Rate"), value: dv.rate, max: 100, text: this.pct(dv.rate),
			hint: __("{0} received lines", [dv.lines || 0]),
			state: dv.rate == null ? "" : dv.rate >= 90 ? "good" : dv.rate >= 75 ? "warn" : "bad",
		}], { cols: 2 });
		this.hbar("delivery", dv.suppliers, {
			label: (r) => r.supplier_name || r.supplier, value: (r) => r.rate,
			colors: (r) => this.c(r.rate >= 90 ? "green" : r.rate >= 75 ? "amber" : "red"),
			format: (v) => `${flt(v).toFixed(0)}%`, click: (r) => this.go_to("Supplier", r.supplier),
			sub: (r) => `${r.on_time}/${r.line_count} lines on time${r.avg_days_late ? ` · late by ${flt(r.avg_days_late).toFixed(1)} days on average` : ""}`,
			empty_message: __("No receipts against purchase orders in this period"),
		});
		});
		this.$root.on("click", "[data-action=register]", () => this.open_register());
	}

	layout() {
		return `
			<div class="aqd-kpis"></div>
			<div class="aqd-grid aqd-grid-2-1">
				${this.card("trend", __("Purchases vs Returns"), __("Amounts inclusive of VAT, by received date"), { chart: true, height: 320, trend: true })}
				${this.card("groups", __("Spend by Item Group"), __("Share of purchases"), { chart: true, height: 200 })}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("top_items", __("Most Procured Items"), __("Top 10 in the period"), {
					chart: true, actions: this.seg("items", [["value", __("By Value")], ["qty", __("By Qty")]]),
				})}
				${this.card("suppliers", __("Top Suppliers"), __("Highest procured from"), { chart: true })}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("concentration", __("Supplier Concentration"), __("How much spend depends on the top suppliers"), { chart: true, height: 200 })}
				${this.card("returned", __("Most Returned Items"), __("Debit notes in the period"), { chart: true })}
			</div>
			<div class="aqd-grid aqd-grid-1-2">
				${this.card("delivery_rate", __("On-Time Delivery"), __("Receipts on or before the PO expected date"))}
				${this.card("delivery", __("Supplier Delivery Performance"), __("On-time share of received lines, by supplier"), { chart: true })}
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
			{ label: __("Total Purchases"), value: this.short(k.total), title: this.money(k.total), foot: this.delta(k.total, k.total_prev, false), tone: "blue", spark: d.trend.purchases },
			{ label: __("Purchase Invoices"), value: format_number(k.invoices, null, 0), foot: this.delta(k.invoices, k.invoices_prev), tone: "navy" },
			{ label: __("Avg Invoice Value"), value: this.short(k.avg_invoice), title: this.money(k.avg_invoice), foot: __("{0} items bought", [k.items]), tone: "navy" },
			{ label: __("Suppliers Used"), value: format_number(k.suppliers, null, 0), foot: __("in the period"), tone: "green" },
			{ label: __("VAT on Purchases"), value: this.short(k.vat), title: this.money(k.vat), foot: __("Net {0}", [this.short(k.net)]), tone: "amber" },
			{ label: __("Returns"), value: this.short(k.returns), title: this.money(k.returns), foot: __("{0} of purchases", [this.pct(k.return_rate)]), tone: "red", spark: d.trend.returns },
			{
				label: __("Payable Outstanding"), value: this.short(k.payable), title: this.money(k.payable),
				foot: k.payable_overdue ? `<span class="aqd-neg">${this.short(k.payable_overdue)} ${__("overdue")}</span>` : __("Nothing overdue"), tone: "navy",
			},
			{ label: __("Unpaid Invoices"), value: format_number(k.payable_count, null, 0), foot: __("all dates"), tone: "blue" },
		]);

		this.combo("trend", d.trend.labels, [
			{ label: __("Purchases"), data: d.trend.purchases, color: this.c("blue") },
			{ label: __("Returns"), data: d.trend.returns, type: "line", color: this.c("red") },
		], { empty_message: __("No purchases in this period") });

		this.donut("groups", d.item_groups.labels, d.item_groups.values, { center_label: __("Spend") });
		this.render_top_items();

		this.hbar("suppliers", d.top_suppliers, {
			label: (r) => r.supplier_name || r.supplier, value: (r) => r.amount, color: this.c("navy"),
			format: (v) => this.short(v), click: (r) => this.go_to("Supplier", r.supplier),
			sub: (r) => `${this.pct(r.share)} of spend · ${r.invoices} invoices · ${r.items} items`,
		});

		const top5 = d.top_suppliers.slice(0, 5);
		const rest = Math.max(0, flt(k.total) - top5.reduce((a, r) => a + flt(r.amount), 0));
		this.donut("concentration",
			[...top5.map((r) => r.supplier_name || r.supplier), ...(rest > 0 ? [__("All others")] : [])],
			[...top5.map((r) => flt(r.amount)), ...(rest > 0 ? [rest] : [])],
			{ center_label: __("Spend") });

		this.hbar("returned", d.top_returned, {
			label: (r) => r.item_name || r.item_code, value: (r) => r.amount, color: this.c("red"),
			format: (v) => this.short(v), click: (r) => this.go_to("Item", r.item_code),
			sub: (r) => `${this.qty(r.qty)} ${r.uom || ""} · ${r.docs} debit notes`,
			empty_message: __("No returns in this period"),
		});

		this.render_prices();

		const today = frappe.datetime.get_today();
		const max_pending = Math.max(0, ...d.open_orders.map((r) => flt(r.pending_value)));
		this.table("open_orders", [
			{ label: __("Item"), html: (r) => `${this.item_label(r)}<div class="aqd-small">${this.esc(r.item_code)}</div>` },
			{ label: __("Orders"), num: true, html: (r) => r.orders },
			{
				label: __("Received"), num: true, html: (r) =>
					`${this.qty(r.received_qty)} / ${this.qty(r.ordered_qty)} <span class="aqd-small">${this.esc(r.uom)}</span>${this.bar(r.received_qty, r.ordered_qty, "green")}`,
			},
			{ label: __("Pending"), num: true, html: (r) => `<b>${this.qty(r.pending_qty)}</b>` },
			{ label: __("Pending Value"), num: true, html: (r) => `${this.money(r.pending_value)}${this.bar(r.pending_value, max_pending)}` },
			{
				label: __("Next Due"), html: (r) => `${this.date(r.next_due)}${r.next_due && r.next_due < today
					? `<span class="aqd-pill red">${__("{0} overdue", [r.overdue_lines])}</span>` : ""}`,
			},
		], d.open_orders, { empty_message: __("No open purchase orders") });

		const reg = d.register;
		this.$root.find('[data-sub="register"]').text(reg.total_rows > reg.rows.length
			? __("Latest {0} of {1} lines", [reg.rows.length, reg.total_rows]) : __("{0} lines", [reg.total_rows]));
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

	render_top_items() {
		if (!this.data) return;
		const by_qty = this.item_mode === "qty";
		this.hbar("top_items", by_qty ? this.data.top_items_qty : this.data.top_items_value, {
			label: (r) => r.item_name || r.item_code,
			value: (r) => (by_qty ? r.qty : r.amount),
			format: by_qty ? (v) => this.qty(v) : (v) => this.short(v),
			color: this.c("blue"),
			click: (r) => this.go_to("Item", r.item_code),
			sub: (r) => (by_qty ? this.money(r.amount) : `${this.qty(r.qty)} ${r.uom || ""}`) + ` · ${r.docs} invoices`,
		});
	}

	render_prices() {
		if (!this.data) return;
		const up = this.price_mode === "up";
		const rows = up ? this.data.price_changes.up : this.data.price_changes.down;
		const max_impact = Math.max(0, ...rows.map((r) => Math.abs(flt(r.impact))));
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
					`<span class="${r.impact > 0 ? "aqd-neg" : "aqd-pos"}">${r.impact > 0 ? "+" : "−"}${this.money(Math.abs(r.impact))}</span>${this.bar(r.impact, max_impact, r.impact > 0 ? "red" : "green")}`,
			},
		], rows, {
			empty_message: up ? __("No price increases on items bought in both periods") : __("No price decreases on items bought in both periods"),
		});
	}

	open_register() {
		const f = this.get_filters();
		frappe.route_options = {
			company: f.company, from_date: f.from_date, to_date: f.to_date,
			supplier: f.supplier || undefined, item_group: f.item_group || undefined,
		};
		frappe.set_route("query-report", "Procurement Register");
	}
}
