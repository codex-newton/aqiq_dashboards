// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt

frappe.pages["sales-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Sales Dashboard"),
		single_column: true,
	});
	wrapper.dashboard = new SalesDashboard(page);
};

frappe.pages["sales-dashboard"].on_page_show = function (wrapper) {
	wrapper.dashboard && wrapper.dashboard.refresh();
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
			${this.card("trend", __("Sales vs Returns"), __("Amounts inclusive of VAT, by invoice date"), { chart: true })}
			<div class="aqd-grid aqd-grid-2-1">
				${this.card("top_items", __("Most Sold Items"), __("Top 10 in the period"), {
					actions: this.seg("items", [["value", __("By Value")], ["qty", __("By Qty")]]),
				})}
				${this.card("groups", __("Sales by Item Group"), __("Share of sales"), { chart: true })}
			</div>
			${this.card("sales_persons", __("Sales Team Leaderboard"), __("Ranked by the user who raised each Sales Invoice"))}
			<div class="aqd-grid aqd-grid-1-1-1">
				${this.card("customers", __("Top Customers"), __("Who brought in the most sales"))}
				${this.card("territories", __("Sales by Territory"), __("Share of sales"))}
				${this.card("returned", __("Most Returned Items"), __("Credit notes in the period"))}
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
			{ label: __("Total Sales"), value: this.money(k.total), foot: this.delta(k.total, k.total_prev), tone: "green" },
			{ label: __("Sales Invoices"), value: format_number(k.invoices, null, 0), foot: this.delta(k.invoices, k.invoices_prev), tone: "blue" },
			{ label: __("Avg Invoice Value"), value: this.money(k.avg_invoice), foot: __("{0} items sold", [k.items]), tone: "navy" },
			{
				label: __("Gross Profit"), value: `<span class="${k.gross_profit < 0 ? "aqd-neg" : ""}">${this.money(k.gross_profit)}</span>`,
				foot: __("{0} margin on net sales", [this.pct(k.gross_margin)]), tone: k.gross_profit < 0 ? "red" : "green",
			},
			{
				label: __("Customers Billed"), value: format_number(k.customers, null, 0),
				foot: k.new_customers ? `<span class="aqd-pos">${__("{0} new", [k.new_customers])}</span> ${__("first invoice this period")}` : __("No new customers"),
				tone: "blue",
			},
			{ label: __("Returns"), value: this.money(k.returns), foot: __("{0} of sales", [this.pct(k.return_rate)]), tone: "red" },
			{
				label: __("Receivable Outstanding"), value: this.money(k.receivable),
				foot: k.receivable_overdue ? `<span class="aqd-neg">${this.money(k.receivable_overdue)} ${__("overdue")}</span>` : __("Nothing overdue"),
				tone: "navy",
			},
		]);

		this.chart("trend", {
			type: "axis-mixed",
			colors: this.colors(0, 4),
			data: {
				labels: d.trend.labels,
				datasets: [
					{ name: __("Sales"), values: d.trend.sales, chartType: "bar" },
					{ name: __("Returns"), values: d.trend.returns, chartType: "line" },
				],
			},
			barOptions: { spaceRatio: 0.45 },
			lineOptions: { dotSize: 4, regionFill: 0 },
			axisOptions: { xIsSeries: 1, shortenYAxisNumbers: 1, xAxisMode: "tick" },
			empty_message: __("No sales in this period"),
		});

		this.chart("groups", {
			type: "donut",
			colors: this.colors(),
			data: { labels: d.item_groups.labels, datasets: [{ values: d.item_groups.values }] },
		});

		this.render_top_items();
		this.sales_team("sales_persons", d.sales_persons);

		this.ranked("customers", d.top_customers, {
			label: (r) => this.link("Customer", r.customer, r.customer_name),
			value: (r) => this.money(r.amount),
			sub: (r) => `${this.pct(r.share)} · ${__("{0} invoices", [r.invoices])}${r.outstanding > 0
				? ` · <span class="aqd-neg">${this.money(r.outstanding)} ${__("owed")}</span>` : ` · <span class="aqd-pos">${__("fully paid")}</span>`}`,
			bar: (r) => r.amount,
			tone: "green",
		});

		this.ranked("territories", d.territories, {
			label: (r) => this.esc(r.name),
			value: (r) => this.money(r.amount),
			sub: (r) => `${this.pct(r.share)} · ${__("{0} customers", [r.customers])}`,
			bar: (r) => r.amount,
			tone: "navy",
		});

		this.ranked("returned", d.top_returned, {
			label: (r) => this.item_label(r),
			value: (r) => `<span class="aqd-neg">${this.money(r.amount)}</span>`,
			sub: (r) => `${this.qty(r.qty)} ${this.esc(r.uom)} · ${__("{0} credit notes", [r.docs])}`,
			bar: (r) => r.amount,
			tone: "red",
		});

		const today = frappe.datetime.get_today();
		this.table("open_orders", [
			{ label: __("Item"), html: (r) => `${this.item_label(r)}<div class="aqd-small">${this.esc(r.item_code)}</div>` },
			{ label: __("Orders"), num: true, html: (r) => r.orders },
			{ label: __("Customers"), num: true, html: (r) => r.customers },
			{ label: __("Ordered"), num: true, html: (r) => `${this.qty(r.ordered_qty)} <span class="aqd-small">${this.esc(r.uom)}</span>` },
			{
				label: __("Delivered"), num: true, html: (r) => {
					const p = r.ordered_qty ? (r.delivered_qty / r.ordered_qty) * 100 : 0;
					return `${this.qty(r.delivered_qty)}<div class="aqd-bar aqd-bar-sm green"><span style="width:${p}%"></span></div>`;
				},
			},
			{ label: __("Pending"), num: true, html: (r) => `<b>${this.qty(r.pending_qty)}</b>` },
			{ label: __("Pending Value"), num: true, html: (r) => this.money(r.pending_value) },
			{
				label: __("Next Due"), html: (r) => `${this.date(r.next_due)}${r.next_due && r.next_due < today
					? `<span class="aqd-pill red">${__("{0} overdue", [r.overdue_lines])}</span>` : ""}`,
			},
		], d.open_orders, { empty_message: __("No sales orders awaiting delivery") });

		const reg = d.register;
		this.$root.find('[data-sub="register"]').text(reg.total_rows > reg.rows.length
			? __("Latest {0} of {1} lines", [reg.rows.length, reg.total_rows])
			: __("{0} lines", [reg.total_rows]));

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
		this.ranked("top_items", by_qty ? this.data.top_items_qty : this.data.top_items_value, {
			label: (r) => this.item_label(r),
			value: (r) => (by_qty ? `${this.qty(r.qty)} ${this.esc(r.uom)}` : this.money(r.amount)),
			sub: (r) => `${this.esc(r.item_code)} · ${__("{0} invoices", [r.docs])} · ${by_qty
				? this.money(r.amount) : `${this.qty(r.qty)} ${this.esc(r.uom)}`}`,
			bar: (r) => (by_qty ? r.qty : r.amount),
			tone: "green",
		});
	}

	open_register() {
		const f = this.get_filters();
		frappe.route_options = {
			company: f.company,
			from_date: f.from_date,
			to_date: f.to_date,
			customer: f.customer || undefined,
		};
		frappe.set_route("query-report", "Sales Register");
	}
}
