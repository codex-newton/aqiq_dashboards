// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt

frappe.pages["sales-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Sales Dashboard"), single_column: true });
	wrapper.dashboard = new SalesDashboard(page);
};

frappe.pages["sales-dashboard"].on_page_show = function (wrapper) {
	wrapper.dashboard && wrapper.dashboard.show();
};

class SalesDashboard extends aqiq_dashboards.Dashboard {
	constructor(page) {
		super(page, {
			title: __("Sales"),
			method: "aqiq_dashboards.api.sales.get_dashboard_data",
			filters: [
				{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
				{ fieldname: "item_group", label: __("Item Group"), fieldtype: "Link", options: "Item Group" },
			],
		});
		this.item_mode = "value";
		this.page.set_primary_action(__("Sales Register"), () => this.open_register(), "list");
		this.on_seg("items", (v) => {
			this.item_mode = v;
			this.render_top_items();
		});
		this.$root.on("click", "[data-action=register]", () => this.open_register());
	}

	layout() {
		return `
			<div class="aqd-kpis"></div>
			<div class="aqd-grid aqd-grid-2-1">
				${this.card("trend", __("Sales vs Returns"), __("Amounts inclusive of VAT, by invoice date"), { chart: true, height: 320, trend: true })}
				${this.card("groups", __("Sales by Item Group"), __("Share of sales"), { chart: true, height: 200 })}
			</div>
			${this.card("calendar", __("Daily Sales"), __("Each square is a day; darker means more sales"))}
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("top_items", __("Most Sold Items"), __("Top 10 in the period"), {
					chart: true, actions: this.seg("items", [["value", __("By Value")], ["qty", __("By Qty")]]),
				})}
				${this.card("customers", __("Top Customers"), __("Who brought in the most sales"), { chart: true })}
			</div>
			${this.card("sales_persons", __("Sales Team Leaderboard"), __("Ranked by the user who raised each Sales Invoice"))}
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("cost_centers", __("Sales by Cost Center"), __("Share of sales"), { chart: true, height: 200 })}
				${this.card("returned", __("Most Returned Items"), __("Credit notes in the period"), { chart: true })}
			</div>
			<div class="aqd-grid aqd-grid-2-1">
				${this.card("pipeline", __("Quotation Pipeline"), __("Quotations raised in the period and what became of them"), { chart: true })}
				${this.card("conversion", __("Win Rate"), __("Won ÷ decided (won, lost, expired)"))}
			</div>
			${this.card("open_orders", __("Pending Deliveries"), __("Open Sales Orders awaiting delivery (all dates)"))}
			${this.card("register", __("Latest Sales"), " ", {
				actions: `<button class="aqd-btn" data-action="register">${__("Open Sales Register")}</button>`,
			})}
		`;
	}

	render() {
		const d = this.data;
		const k = d.kpis;

		this.kpis([
			{ label: __("Total Sales"), value: this.short(k.total), title: this.money(k.total), foot: this.delta(k.total, k.total_prev), tone: "blue", spark: d.trend.sales },
			{ label: __("Sales Invoices"), value: format_number(k.invoices, null, 0), foot: this.delta(k.invoices, k.invoices_prev), tone: "navy", spark: d.trend.invoices },
			{ label: __("Avg Invoice Value"), value: this.short(k.avg_invoice), title: this.money(k.avg_invoice), foot: __("{0} items sold", [k.items]), tone: "navy" },
			{
				label: __("Gross Profit"), value: this.short(k.gross_profit), title: this.money(k.gross_profit),
				foot: __("{0} margin on net sales", [this.pct(k.gross_margin)]), tone: k.gross_profit < 0 ? "red" : "green",
			},
			{
				label: __("Customers Billed"), value: format_number(k.customers, null, 0),
				foot: k.new_customers ? `<span class="aqd-pos">${__("{0} new", [k.new_customers])}</span> ${__("this period")}` : __("No new customers"),
				tone: "green",
			},
			{ label: __("Returns"), value: this.short(k.returns), title: this.money(k.returns), foot: __("{0} of sales", [this.pct(k.return_rate)]), tone: "red", spark: d.trend.returns },
			{ label: __("VAT on Sales"), value: this.short(k.vat), title: this.money(k.vat), foot: __("Output tax charged"), tone: "amber" },
			{
				label: __("Receivable"), value: this.short(k.receivable), title: this.money(k.receivable),
				foot: k.receivable_overdue ? `<span class="aqd-neg">${this.short(k.receivable_overdue)} ${__("overdue")}</span>` : __("Nothing overdue"),
				tone: "navy",
			},
		]);

		this.combo("trend", d.trend.labels, [
			{ label: __("Sales"), data: d.trend.sales, color: this.c("blue") },
			{ label: __("Returns"), data: d.trend.returns, type: "line", color: this.c("red") },
		], { empty_message: __("No sales in this period") });

		this.donut("groups", d.item_groups.labels, d.item_groups.values, { center_label: __("Sales") });
		this.calendar("calendar", d.calendar, this.get_filters().to_date);
		this.render_top_items();

		this.hbar("customers", d.top_customers, {
			label: (r) => r.customer_name || r.customer, value: (r) => r.amount, color: this.c("green"),
			format: (v) => this.short(v), click: (r) => this.go_to("Customer", r.customer),
			sub: (r) => `${this.pct(r.share)} of sales · ${r.invoices} invoices${r.outstanding > 0 ? ` · ${this.short(r.outstanding)} owed` : ""}`,
		});

		this.sales_team("sales_persons", d.sales_persons);
		this.donut("cost_centers", d.cost_centers.labels, d.cost_centers.values, { center_label: __("Sales") });

		this.hbar("returned", d.top_returned, {
			label: (r) => r.item_name || r.item_code, value: (r) => r.amount, color: this.c("red"),
			format: (v) => this.short(v), click: (r) => this.go_to("Item", r.item_code),
			sub: (r) => `${this.qty(r.qty)} ${r.uom || ""} · ${r.docs} credit notes`,
			empty_message: __("No returns in this period"),
		});

		const q = d.pipeline;
		const stages = [
			{ label: __("Quoted"), value: q.quoted, count: q.quoted_count, tone: "blue" },
			{ label: __("Won (ordered)"), value: q.won, count: q.won_count, tone: "green" },
			{ label: __("Still open"), value: q.open, count: q.open_count, tone: "blue-2" },
			{ label: __("Lost"), value: q.lost, count: q.lost_count, tone: "red" },
			{ label: __("Expired"), value: q.expired, count: q.expired_count, tone: "slate" },
		];
		this.hbar("pipeline", flt(q.quoted) ? stages : [], {
			label: (r) => r.label, value: (r) => r.value, colors: (r) => this.c(r.tone), format: (v) => this.short(v),
			sub: (r) => `${r.count || 0} quotations`, empty_message: __("No quotations in this period"),
		});
		const win = q.conversion;
		this.gauges("conversion", [
			{
				label: __("Win Rate"), value: win, max: 100, text: this.pct(win), hint: __("By value"),
				state: win == null ? "" : win >= 50 ? "good" : win >= 25 ? "warn" : "bad",
			},
			{
				label: __("Open Pipeline"), value: flt(q.quoted) ? (flt(q.open) / flt(q.quoted)) * 100 : null, max: 100,
				text: this.short(q.open), hint: __("{0} quotations awaiting a decision", [q.open_count || 0]),
			},
		], { cols: 2 });

		const today = frappe.datetime.get_today();
		const max_pending = Math.max(0, ...d.open_orders.map((r) => flt(r.pending_value)));
		this.table("open_orders", [
			{ label: __("Item"), html: (r) => `${this.item_label(r)}<div class="aqd-small">${this.esc(r.item_code)}</div>` },
			{ label: __("Orders"), num: true, html: (r) => r.orders },
			{ label: __("Customers"), num: true, html: (r) => r.customers },
			{
				label: __("Delivered"), num: true, html: (r) =>
					`${this.qty(r.delivered_qty)} / ${this.qty(r.ordered_qty)} <span class="aqd-small">${this.esc(r.uom)}</span>${this.bar(r.delivered_qty, r.ordered_qty, "green")}`,
			},
			{ label: __("Pending"), num: true, html: (r) => `<b>${this.qty(r.pending_qty)}</b>` },
			{ label: __("Pending Value"), num: true, html: (r) => `${this.money(r.pending_value)}${this.bar(r.pending_value, max_pending)}` },
			{
				label: __("Next Due"), html: (r) => `${this.date(r.next_due)}${r.next_due && r.next_due < today
					? `<span class="aqd-pill red">${__("{0} overdue", [r.overdue_lines])}</span>` : ""}`,
			},
		], d.open_orders, { empty_message: __("No sales orders awaiting delivery") });

		const reg = d.register;
		this.$root.find('[data-sub="register"]').text(reg.total_rows > reg.rows.length
			? __("Latest {0} of {1} lines", [reg.rows.length, reg.total_rows]) : __("{0} lines", [reg.total_rows]));
		this.table("register", [
			{ label: __("Date"), html: (r) => this.date(r.posting_date) },
			{
				label: __("Invoice"), html: (r) => `${this.link("Sales Invoice", r.invoice)}${r.is_return
					? `<span class="aqd-pill red">${__("Return")}</span>` : ""}`,
			},
			{ label: __("Customer"), clip: true, html: (r) => this.esc(r.customer_name || r.customer) },
			{ label: __("Item Code"), html: (r) => this.esc(r.item_code) },
			{ label: __("Item"), clip: true, html: (r) => this.esc(r.item_name) },
			{ label: __("Qty"), num: true, html: (r) => `${this.qty(r.qty)} <span class="aqd-small">${this.esc(r.uom)}</span>` },
			{ label: __("Amount (Incl. VAT)"), num: true, html: (r) => `<b>${this.money(r.gross_amount)}</b>` },
		], reg.rows, { row_class: (r) => (r.is_return ? "is-return" : ""), empty_message: __("No sales invoices in this period") });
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

	open_register() {
		const f = this.get_filters();
		frappe.route_options = { company: f.company, from_date: f.from_date, to_date: f.to_date, customer: f.customer || undefined };
		frappe.set_route("query-report", "Sales Register");
	}
}
