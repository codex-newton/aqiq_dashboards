// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt

frappe.pages["executive-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Executive Dashboard"), single_column: true });
	wrapper.dashboard = new ExecutiveDashboard(page);
};

frappe.pages["executive-dashboard"].on_page_show = function (wrapper) {
	wrapper.dashboard && wrapper.dashboard.show();
};

const EXEC_MODULES = [
	["sales-dashboard", "Sales", "Customers, products, sales team and deliveries"],
	["procurement-dashboard", "Procurement", "Suppliers, purchases, returns and prices"],
	["stock-dashboard", "Stock", "Warehouses, transfers, reorders and slow stock"],
	["accounting-dashboard", "Accounting", "Profit, cash, debtors, creditors and withholding"],
	["admin-dashboard", "Admin", "Petty cash balances, spending and top-ups"],
];

class ExecutiveDashboard extends aqiq_dashboards.Dashboard {
	constructor(page) {
		super(page, { title: __("Executive Overview"), method: "aqiq_dashboards.api.executive.get_dashboard_data" });
		this.$root.on("click", "[data-route]", (e) => {
			e.preventDefault();
			this.go($(e.currentTarget).attr("data-route"));
		});
	}

	/** The dashboards this user may open (each has its own role), plus HR when Aqiq HRM
	 * Reports is installed. */
	modules() {
		const pages = frappe.boot.page_info || {};
		const all = [...EXEC_MODULES, ["hr-dashboard", "HR", "Attendance, leave, lateness and headcount"]];
		return all.filter(([route]) => pages[route]);
	}

	/** Links to the module dashboards, above the filters and heading. */
	top() {
		const modules = this.modules();
		return `
			<div class="aqd-top">
				<div class="aqd-links" style="--aqd-link-cols: ${modules.length}">${modules.map(([route, title, desc]) => `
					<a class="aqd-link-card" href="/app/${route}" data-route="${route}">
						<div class="t">${__(title)}<span>→</span></div>
						<div class="d">${__(desc)}</div>
					</a>`).join("")}
				</div>
			</div>`;
	}

	layout() {
		return `
			<div class="aqd-hero" data-section="hero"></div>
			<div class="aqd-kpis"></div>
			<div class="aqd-grid aqd-grid-2-1">
				${this.card("pulse", __("Business Pulse"), __("Sales and purchases (incl. VAT) with net profit"), { chart: true, height: 330, trend: true })}
				${this.card("attention", `${__("Needs Attention")}<span class="aqd-count" data-count="attention" hidden></span>`, __("What to look at first"))}
			</div>
			${this.card("ratios", __("Health Indicators"), __("Cash cycle, margins and stock cover for the period"))}
			<div class="aqd-grid aqd-grid-1-1-1">
				${this.card("customers", __("Top Customers"), __("Sales this period"), { chart: true })}
				${this.card("team", __("Sales Leaders"), __("By invoices raised"))}
				${this.card("sold", __("Best-Selling Items"), __("Sales value"), { chart: true })}
			</div>
			<div class="aqd-grid aqd-grid-1-1-1">
				${this.card("suppliers", __("Top Suppliers"), __("Purchases this period"), { chart: true })}
				${this.card("bought", __("Most Procured Items"), __("Purchase value"), { chart: true })}
				${this.card("branches", __("Stock by Warehouse"), __("Value held now"), { chart: true, height: 220 })}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("ar_aging", __("Receivables Ageing"), __("What customers owe, by due date"))}
				${this.card("ap_aging", __("Payables Ageing"), __("What we owe suppliers, by due date"))}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("debtors", __("Largest Debtors"), __("Outstanding as at the To date"), { chart: true })}
				${this.card("cash", __("Cash Flow"), __("Collections vs payments"), { chart: true, height: 260, trend: true })}
			</div>
		`;
	}

	render() {
		const d = this.data;
		const k = d.kpis;

		this.render_hero();

		this.kpis([
			{
				label: __("Gross Profit"), value: this.short(k.gross_profit), title: this.money(k.gross_profit),
				foot: __("{0} gross margin", [this.pct(k.gross_margin)]), tone: k.gross_profit < 0 ? "red" : "green",
			},
			{ label: __("Expenses"), value: this.short(k.expense), title: this.money(k.expense), foot: this.delta(k.expense, k.expense_prev, false), tone: "navy" },
			{
				label: __("Purchases"), value: this.short(k.purchases), title: this.money(k.purchases),
				foot: this.delta(k.purchases, k.purchases_prev, false), tone: "blue", spark: d.pulse.purchases,
			},
			{
				label: __("Collections"), value: this.short(k.collected), title: this.money(k.collected),
				foot: this.delta(k.collected, k.collected_prev), tone: "green", spark: d.cash_trend.received,
			},
			{ label: __("Stock Value"), value: this.short(k.stock_value), title: this.money(k.stock_value), foot: __("{0} items in stock", [k.skus]), tone: "navy" },
			{
				label: __("Payables"), value: this.short(k.payable), title: this.money(k.payable),
				foot: k.payable_overdue ? `<span class="aqd-neg">${this.short(k.payable_overdue)} ${__("overdue")}</span>` : __("Nothing overdue"), tone: "amber",
			},
			{
				label: k.vat_net >= 0 ? __("Net VAT Payable") : __("Net VAT Refundable"), value: this.short(Math.abs(k.vat_net)),
				title: this.money(k.vat_net), foot: __("{0} invoices · {1} customers", [format_number(k.invoices, null, 0), k.customers]), tone: "amber",
			},
			{
				label: __("Stock Alerts"), value: format_number(k.below_reorder, null, 0),
				foot: k.out_of_stock ? `<span class="aqd-neg">${__("{0} out of stock", [k.out_of_stock])}</span>` : __("below reorder level"),
				tone: k.out_of_stock ? "red" : "green",
			},
		]);

		this.combo("pulse", d.pulse.labels, [
			{ label: __("Sales"), data: d.pulse.sales, color: this.c("blue") },
			{ label: __("Purchases"), data: d.pulse.purchases, color: this.c("navy") },
			{ label: __("Net Profit"), data: d.pulse.profit, type: "line", color: this.c("green") },
		], { empty_message: __("No activity in this period") });

		this.render_attention();

		const days = (v) => (v == null ? "—" : `${format_number(v, null, 0)}d`);
		this.gauges("ratios", this.ratio_tiles(d.ratios, [
			{
				label: __("Gross Margin"), value: k.gross_margin, max: 60, text: this.pct(k.gross_margin), hint: __("Gross profit ÷ net sales"),
				state: k.gross_margin >= 25 ? "good" : k.gross_margin >= 10 ? "warn" : "bad",
			},
			{
				label: __("Net Margin"), value: Math.max(k.net_margin, 0), max: 40, text: this.pct(k.net_margin), hint: __("Net profit ÷ income"),
				state: k.net_margin >= 10 ? "good" : k.net_margin >= 0 ? "warn" : "bad",
			},
			{
				label: __("Days of Stock Cover"), value: k.days_cover, max: 240, text: days(k.days_cover), hint: __("Stock ÷ daily issues"),
				state: k.days_cover == null ? "" : k.days_cover <= 90 ? "good" : k.days_cover <= 180 ? "warn" : "bad",
			},
			{
				label: __("Sales Return Rate"), value: k.sales_return_rate, max: 10, text: this.pct(k.sales_return_rate), hint: __("Credit notes ÷ sales"),
				state: k.sales_return_rate <= 2 ? "good" : k.sales_return_rate <= 5 ? "warn" : "bad",
			},
		]));

		this.hbar("customers", d.top_customers, {
			label: (r) => r.customer_name || r.customer, value: (r) => r.amount, color: this.c("green"),
			format: (v) => this.short(v), click: (r) => this.go_to("Customer", r.customer),
			sub: (r) => `${this.pct(r.share)} of sales${r.outstanding > 0 ? ` · ${this.short(r.outstanding)} owed` : ""}`,
		});
		this.sales_team("team", d.sales_team, { compact: true });
		this.hbar("sold", d.top_sold, {
			label: (r) => r.item_name || r.item_code, value: (r) => r.amount, color: this.c("blue"),
			format: (v) => this.short(v), click: (r) => this.go_to("Item", r.item_code),
			sub: (r) => `${this.qty(r.qty)} ${r.uom || ""}`,
		});
		this.hbar("suppliers", d.top_suppliers, {
			label: (r) => r.supplier_name || r.supplier, value: (r) => r.amount, color: this.c("navy"),
			format: (v) => this.short(v), click: (r) => this.go_to("Supplier", r.supplier),
			sub: (r) => `${this.pct(r.share)} of spend`,
		});
		this.hbar("bought", d.top_bought, {
			label: (r) => r.item_name || r.item_code, value: (r) => r.amount, color: this.c("blue-2"),
			format: (v) => this.short(v), click: (r) => this.go_to("Item", r.item_code),
			sub: (r) => `${this.qty(r.qty)} ${r.uom || ""}`,
		});
		this.donut("branches", d.branches.map((b) => b.warehouse_name || b.warehouse), d.branches.map((b) => b.stock_value),
			{ center_label: __("Top warehouses") });

		this.aging("ar_aging", d.receivable_aging, k.receivable);
		this.aging("ap_aging", d.payable_aging, k.payable);

		this.hbar("debtors", d.top_debtors, {
			label: (r) => r.party_name || r.party, value: (r) => r.outstanding, color: this.c("red"),
			format: (v) => this.short(v), click: (r) => this.go_to("Customer", r.party),
			sub: (r) => (r.overdue ? `${this.short(r.overdue)} overdue · oldest ${r.oldest_days} days` : "Nothing overdue"),
		});

		this.combo("cash", d.cash_trend.labels, [
			{ label: __("Collected"), data: d.cash_trend.received, color: this.c("green") },
			{ label: __("Paid Out"), data: d.cash_trend.paid, color: this.c("navy") },
		], { empty_message: __("No payments in this period") });
	}

	render_hero() {
		const d = this.data;
		const k = d.kpis;
		const hour = new Date().getHours();
		const greeting = hour < 12 ? __("Good morning") : hour < 17 ? __("Good afternoon") : __("Good evening");
		const first = ((frappe.boot.user && frappe.boot.user.first_name) || frappe.user.full_name() || "").split(" ")[0];
		const f = this.get_filters();
		const spark = (values) => this.sparkline(values).replace('class="aqd-spark"', 'class="aqd-spark-hero"');

		const stat = (label, value, title, foot, s) => `
			<div class="aqd-hero-stat">
				<div class="l">${label}</div>
				<div class="v" title="${this.esc(title)}">${value}</div>
				<div class="f">${foot}</div>
				${s || ""}
			</div>`;

		this.section("hero").html(`
			<div class="aqd-hero-top">
				<div>
					<div class="aqd-hero-greet">${greeting}${first ? `, ${this.esc(first)}` : ""}</div>
					<div class="aqd-hero-sub">${this.esc(d.company)} · ${this.date(f.from_date)} – ${this.date(f.to_date)}</div>
				</div>
				<div class="aqd-hero-badge">${__(this.period)}</div>
			</div>
			<div class="aqd-hero-stats">
				${stat(__("Sales"), this.short(k.sales), this.money(k.sales), this.delta(k.sales, k.sales_prev), spark(d.pulse.sales))}
				${stat(__("Net Profit"), this.short(k.profit), this.money(k.profit), this.delta(k.profit, k.profit_prev), spark(d.pulse.profit))}
				${stat(__("Cash & Bank"), this.short(k.cash), this.money(k.cash), this.currency_breakdown(k.cash_currencies) || __("as at {0}", [this.date(f.to_date)]), spark(d.cash_trend.received))}
				${stat(__("Receivables"), this.short(k.receivable), this.money(k.receivable),
					k.receivable_overdue ? `${this.short(k.receivable_overdue)} ${__("overdue")}` : __("Nothing overdue"))}
			</div>`);
		this.fit(".aqd-hero-stat .v", 18);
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
						${a.amount != null ? `<span class="${a.level === "danger" ? "aqd-neg" : ""}">${this.short(Math.abs(a.amount))}</span>` : ""}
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
