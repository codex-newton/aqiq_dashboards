// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt

frappe.pages["executive-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Executive Dashboard"),
		single_column: true,
	});
	wrapper.dashboard = new ExecutiveDashboard(page);
};

frappe.pages["executive-dashboard"].on_page_show = function (wrapper) {
	wrapper.dashboard && wrapper.dashboard.refresh();
};

const EXEC_MODULES = [
	["sales-dashboard", "Sales", "Customers, products, sales team and deliveries"],
	["procurement-dashboard", "Procurement", "Suppliers, purchases, returns and prices"],
	["stock-dashboard", "Stock", "Warehouses, transfers, reorders and slow stock"],
	["accounting-dashboard", "Accounting", "Profit, cash, debtors, creditors and withholding"],
];

class ExecutiveDashboard extends aqiq_dashboards.Dashboard {
	constructor(page) {
		super(page, {
			title: __("Executive Overview"),
			method: "aqiq_dashboards.api.executive.get_dashboard_data",
		});
		this.$root.on("click", "[data-route]", (e) => {
			e.preventDefault();
			this.go($(e.currentTarget).attr("data-route"));
		});
	}

	layout() {
		return `
			<div class="aqd-hero" data-section="hero"></div>
			<div class="aqd-kpis"></div>
			<div class="aqd-grid aqd-grid-2-1">
				${this.card("pulse", __("Business Pulse"), __("Net sales and purchases (excl. VAT) with net profit"), { chart: true })}
				${this.card("attention", `${__("Needs Attention")}<span class="aqd-count" data-count="attention" hidden></span>`, __("What to look at first"))}
			</div>
			${this.card("ratios", __("Health Indicators"), __("Cash cycle, margins and stock cover for the period"))}
			<div class="aqd-grid aqd-grid-1-1-1">
				${this.card("customers", __("Top Customers"), __("By sales this period"))}
				${this.card("team", __("Sales Leaders"), __("By invoices raised"))}
				${this.card("sold", __("Best-Selling Items"), __("By sales value"))}
			</div>
			<div class="aqd-grid aqd-grid-1-1-1">
				${this.card("suppliers", __("Top Suppliers"), __("By purchases this period"))}
				${this.card("bought", __("Most Procured Items"), __("By purchase value"))}
				${this.card("branches", __("Stock by Warehouse"), __("Current value held"))}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("ar_aging", __("Receivables Ageing"), __("What customers owe, by due date"))}
				${this.card("ap_aging", __("Payables Ageing"), __("What we owe suppliers, by due date"))}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("debtors", __("Largest Debtors"), __("Outstanding as at the To date"))}
				${this.card("cash", __("Cash Flow"), __("Collections vs payments"), { chart: true })}
			</div>
			<div class="aqd-links">${EXEC_MODULES.map(([route, title, desc]) => `
				<a class="aqd-link-card" href="/app/${route}" data-route="${route}">
					<div class="t">${__(title)}<span>→</span></div>
					<div class="d">${__(desc)}</div>
				</a>`).join("")}
			</div>
		`;
	}

	render() {
		const d = this.data;
		const k = d.kpis;

		this.render_hero();

		this.kpis([
			{
				label: __("Gross Profit"), value: `<span class="${k.gross_profit < 0 ? "aqd-neg" : ""}">${this.money(k.gross_profit)}</span>`,
				foot: __("{0} gross margin", [this.pct(k.gross_margin)]), tone: "green",
			},
			{ label: __("Expenses"), value: this.money(k.expense), foot: this.delta(k.expense, k.expense_prev, false), tone: "navy" },
			{ label: __("Purchases"), value: this.money(k.purchases), foot: this.delta(k.purchases, k.purchases_prev, false), tone: "blue" },
			{ label: __("Stock Value"), value: this.money(k.stock_value), foot: __("{0} items in stock", [k.skus]), tone: "navy" },
			{
				label: __("Payables"), value: this.money(k.payable),
				foot: k.payable_overdue ? `<span class="aqd-neg">${this.money(k.payable_overdue)} ${__("overdue")}</span>` : __("Nothing overdue"),
				tone: "amber",
			},
			{ label: __("Collections"), value: this.money(k.collected), foot: this.delta(k.collected, k.collected_prev), tone: "green" },
		]);

		this.chart("pulse", {
			type: "axis-mixed",
			height: 360,
			colors: this.colors(0, 1, 2),
			data: {
				labels: d.pulse.labels,
				datasets: [
					{ name: __("Net Sales"), values: d.pulse.sales, chartType: "bar" },
					{ name: __("Purchases"), values: d.pulse.purchases, chartType: "bar" },
					{ name: __("Net Profit"), values: d.pulse.profit, chartType: "line" },
				],
			},
			barOptions: { spaceRatio: 0.35 },
			lineOptions: { dotSize: 4, regionFill: 0 },
			axisOptions: { xIsSeries: 1, shortenYAxisNumbers: 1, xAxisMode: "tick" },
			empty_message: __("No activity in this period"),
		});

		this.render_attention();

		const days = (v) => (v == null ? "—" : `${format_number(v, null, 0)} ${__("days")}`);
		this.metrics("ratios", this.ratio_tiles(d.ratios, [
			{
				label: __("Gross Margin"), value: this.pct(k.gross_margin), hint: __("Gross profit ÷ net sales"),
				state: k.gross_margin >= 25 ? "good" : k.gross_margin >= 10 ? "warn" : "bad",
			},
			{
				label: __("Net Margin"), value: this.pct(k.net_margin), hint: __("Net profit ÷ income"),
				state: k.net_margin >= 10 ? "good" : k.net_margin >= 0 ? "warn" : "bad",
			},
			{
				label: __("Days of Stock Cover"), value: days(k.days_cover), hint: __("Stock value ÷ average daily issues"),
				state: k.days_cover == null ? "" : k.days_cover <= 90 ? "good" : k.days_cover <= 180 ? "warn" : "bad",
			},
			{
				label: __("Sales Return Rate"), value: this.pct(k.sales_return_rate), hint: __("Credit notes ÷ sales"),
				state: k.sales_return_rate <= 2 ? "good" : k.sales_return_rate <= 5 ? "warn" : "bad",
			},
		]));

		this.ranked("customers", d.top_customers, {
			label: (r) => this.link("Customer", r.customer, r.customer_name),
			value: (r) => this.money(r.amount),
			sub: (r) => `${this.pct(r.share)}${r.outstanding > 0 ? ` · <span class="aqd-neg">${this.money(r.outstanding)} ${__("owed")}</span>` : ""}`,
			bar: (r) => r.amount,
			tone: "green",
		});

		this.sales_team("team", d.sales_team, { compact: true });

		this.ranked("sold", d.top_sold, {
			label: (r) => this.item_label(r),
			value: (r) => this.money(r.amount),
			sub: (r) => `${this.qty(r.qty)} ${this.esc(r.uom)}`,
			bar: (r) => r.amount,
		});

		this.ranked("suppliers", d.top_suppliers, {
			label: (r) => this.link("Supplier", r.supplier, r.supplier_name),
			value: (r) => this.money(r.amount),
			sub: (r) => `${this.pct(r.share)} ${__("of spend")}`,
			bar: (r) => r.amount,
			tone: "navy",
		});

		this.ranked("bought", d.top_bought, {
			label: (r) => this.item_label(r),
			value: (r) => this.money(r.amount),
			sub: (r) => `${this.qty(r.qty)} ${this.esc(r.uom)}`,
			bar: (r) => r.amount,
			tone: "navy",
		});

		this.ranked("branches", d.branches, {
			label: (r) => this.link("Warehouse", r.warehouse, r.warehouse_name),
			value: (r) => this.money(r.stock_value),
			sub: (r) => __("{0} items in stock", [r.skus]),
			bar: (r) => r.stock_value,
		});

		this.aging("ar_aging", d.receivable_aging, k.receivable);
		this.aging("ap_aging", d.payable_aging, k.payable);

		this.ranked("debtors", d.top_debtors, {
			label: (r) => this.link("Customer", r.party, r.party_name),
			value: (r) => this.money(r.outstanding),
			sub: (r) => r.overdue
				? `<span class="aqd-neg">${this.money(r.overdue)} ${__("overdue")}</span>${r.oldest_days ? ` · ${__("oldest {0} days", [r.oldest_days])}` : ""}`
				: __("Nothing overdue"),
			bar: (r) => r.outstanding,
			tone: "red",
		});

		this.chart("cash", {
			type: "bar",
			colors: this.colors(2, 1),
			data: {
				labels: d.cash_trend.labels,
				datasets: [
					{ name: __("Collected"), values: d.cash_trend.received },
					{ name: __("Paid Out"), values: d.cash_trend.paid },
				],
			},
			barOptions: { spaceRatio: 0.35 },
			axisOptions: { xIsSeries: 1, shortenYAxisNumbers: 1, xAxisMode: "tick" },
			empty_message: __("No payments in this period"),
		});
	}

	render_hero() {
		const k = this.data.kpis;
		const hour = new Date().getHours();
		const greeting = hour < 12 ? __("Good morning") : hour < 17 ? __("Good afternoon") : __("Good evening");
		const first = (frappe.boot.user.first_name || frappe.user.full_name() || "").split(" ")[0];
		const f = this.get_filters();

		const stat = (label, value, foot) => `
			<div class="aqd-hero-stat">
				<div class="l">${label}</div>
				<div class="v">${value}</div>
				<div class="f">${foot}</div>
			</div>`;

		this.section("hero").html(`
			<div class="aqd-hero-top">
				<div>
					<div class="aqd-hero-greet">${greeting}${first ? `, ${this.esc(first)}` : ""}</div>
					<div class="aqd-hero-sub">${this.esc(this.data.company)} · ${this.date(f.from_date)} – ${this.date(f.to_date)}</div>
				</div>
				<div class="aqd-hero-badge">${__(this.period)}</div>
			</div>
			<div class="aqd-hero-stats">
				${stat(__("Sales"), this.money(k.sales), this.delta(k.sales, k.sales_prev))}
				${stat(__("Net Profit"), this.money(k.profit), this.delta(k.profit, k.profit_prev))}
				${stat(__("Cash & Bank"), this.money(k.cash), __("as at {0}", [this.date(f.to_date)]))}
				${stat(__("Receivables"), this.money(k.receivable), k.receivable_overdue
					? `${this.money(k.receivable_overdue)} ${__("overdue")}` : __("Nothing overdue"))}
			</div>`);
		this.fit(".aqd-hero-stat .v", 16);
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
					<div class="aqd-alert-title">
						<span>${this.esc(a.title)}</span>
						${a.amount != null ? `<span class="${a.level === "danger" ? "aqd-neg" : ""}">${this.money(Math.abs(a.amount))}</span>` : ""}
					</div>
					<div class="aqd-alert-detail">${this.esc(a.detail)}</div>
				</div>
				${a.route ? `<a class="aqd-alert-go" href="/app/${a.route}" data-route="${a.route}">${__("View")} →</a>` : ""}
			</div>`).join(""));
	}

	go(route) {
		const f = this.get_filters();
		frappe.route_options = { company: f.company, from_date: f.from_date, to_date: f.to_date, period: this.period };
		frappe.set_route(route);
	}
}
