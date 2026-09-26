// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt

frappe.pages["accounting-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Accounting Dashboard"),
		single_column: true,
	});
	wrapper.dashboard = new AccountingDashboard(page);
};

frappe.pages["accounting-dashboard"].on_page_show = function (wrapper) {
	wrapper.dashboard && wrapper.dashboard.refresh();
};

class AccountingDashboard extends aqiq_dashboards.Dashboard {
	constructor(page) {
		super(page, {
			title: __("Accounting"),
			method: "aqiq_dashboards.api.accounting.get_dashboard_data",
		});
		this.page.set_primary_action(__("Accounts Receivable"), () => this.open_ar(), "list");
	}

	layout() {
		return `
			<div class="aqd-kpis"></div>
			${this.card("ratios", __("Working Capital Health"), __("How fast money comes in and goes out"))}
			${this.card("pl", __("Income vs Expenses"), __("From the general ledger, with net profit"), { chart: true })}
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("ar_aging", __("Receivables Ageing"), __("As at the To date, by due date"))}
				${this.card("ap_aging", __("Payables Ageing"), __("As at the To date, by due date"))}
			</div>
			${this.card("debtors", __("Customers with the Highest Debt"), __("Outstanding as at the To date"))}
			<div class="aqd-grid aqd-grid-1-1-1">
				${this.card("customers", __("Top Customers by Sales"), __("Who brought in the most sales this period"))}
				${this.card("creditors", __("Suppliers We Owe Most"), __("Outstanding as at the To date"))}
				${this.card("expenses", __("Top Expense Heads"), __("Spend in the period"))}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("cash", __("Collections vs Payments"), __("Payment Entries in the period"), { chart: true })}
				${this.card("wh_customers", __("Withholding by Customers"), __("Tax customers withheld when paying us"))}
			</div>
			${this.card("wh_suppliers", __("Withholding on Suppliers"), __("Tax we withheld from supplier payments and invoices"))}
		`;
	}

	render() {
		const d = this.data;
		const k = d.kpis;

		this.kpis([
			{ label: __("Revenue"), value: this.money(k.income), foot: this.delta(k.income, k.income_prev), tone: "green" },
			{ label: __("Expenses"), value: this.money(k.expense), foot: this.delta(k.expense, k.expense_prev, false), tone: "navy" },
			{
				label: __("Net Profit"), value: `<span class="${k.profit < 0 ? "aqd-neg" : ""}">${this.money(k.profit)}</span>`,
				foot: __("{0} margin", [this.pct(k.margin)]), tone: k.profit < 0 ? "red" : "green",
			},
			{ label: __("Cash & Bank"), value: this.money(k.cash), foot: __("Balance as at the To date"), tone: "blue" },
			{
				label: __("Receivables"), value: this.money(k.receivable),
				foot: k.receivable_overdue ? `<span class="aqd-neg">${this.money(k.receivable_overdue)} ${__("overdue")}</span> · ${__("{0} debtors", [k.debtors])}` : __("Nothing overdue"),
				tone: "blue",
			},
			{
				label: __("Payables"), value: this.money(k.payable),
				foot: k.payable_overdue ? `<span class="aqd-neg">${this.money(k.payable_overdue)} ${__("overdue")}</span>` : __("Nothing overdue"),
				tone: "navy",
			},
			{ label: __("Collections"), value: this.money(k.collected), foot: this.delta(k.collected, k.collected_prev), tone: "green" },
			{
				label: __("Withheld by Customers"), value: this.money(k.wh_customers),
				foot: k.wh_configured ? __("{0} withheld from suppliers", [this.money(k.wh_suppliers)]) : __("No withholding accounts found"),
				tone: "amber",
			},
		]);

		this.metrics("ratios", this.ratio_tiles(d.ratios));

		this.chart("pl", {
			type: "axis-mixed",
			colors: this.colors(2, 1, 0),
			data: {
				labels: d.pl_trend.labels,
				datasets: [
					{ name: __("Income"), values: d.pl_trend.income, chartType: "bar" },
					{ name: __("Expenses"), values: d.pl_trend.expense, chartType: "bar" },
					{ name: __("Net Profit"), values: d.pl_trend.profit, chartType: "line" },
				],
			},
			barOptions: { spaceRatio: 0.35 },
			lineOptions: { dotSize: 4, regionFill: 0 },
			axisOptions: { xIsSeries: 1, shortenYAxisNumbers: 1, xAxisMode: "tick" },
			empty_message: __("No income or expense entries in this period"),
		});

		this.aging("ar_aging", d.receivable_aging, k.receivable);
		this.aging("ap_aging", d.payable_aging, k.payable);

		this.table("debtors", [
			{ label: __("Customer"), html: (r) => this.link("Customer", r.party, r.party_name) },
			{ label: __("Outstanding"), num: true, html: (r) => `<b>${this.money(r.outstanding)}</b>` },
			{ label: __("Overdue"), num: true, html: (r) => (r.overdue ? `<span class="aqd-neg">${this.money(r.overdue)}</span>` : "—") },
			{ label: __("90+ Days"), num: true, html: (r) => (r.d90p ? `<span class="aqd-neg">${this.money(r.d90p)}</span>` : "—") },
			{ label: __("Oldest"), num: true, html: (r) => (r.oldest_days ? __("{0} days", [r.oldest_days]) : "—") },
			{ label: __("Invoices"), num: true, html: (r) => r.invoices },
			{
				label: __("Credit Limit"), num: true, html: (r) => {
					if (!r.credit_limit) return `<span class="aqd-small">${__("Not set")}</span>`;
					const over = r.outstanding > r.credit_limit;
					return `${this.money(r.credit_limit)}${over ? `<span class="aqd-pill red">${__("Over")}</span>` : ""}`;
				},
			},
			{ label: __("Sales This Period"), num: true, html: (r) => (r.sales ? `<span class="aqd-pos">${this.money(r.sales)}</span>` : "—") },
		], d.top_debtors, { empty_message: __("No customer balances outstanding") });

		this.ranked("customers", d.top_customers, {
			label: (r) => this.link("Customer", r.customer, r.customer_name),
			value: (r) => this.money(r.sales),
			sub: (r) => `${this.pct(r.share)} · ${__("{0} invoices", [r.invoices])}${r.outstanding > 0
				? ` · <span class="aqd-neg">${this.money(r.outstanding)} ${__("owed")}</span>` : ""}`,
			bar: (r) => r.sales,
			tone: "green",
		});

		this.ranked("creditors", d.top_creditors, {
			label: (r) => this.link("Supplier", r.party, r.party_name),
			value: (r) => this.money(r.outstanding),
			sub: (r) => r.overdue
				? `<span class="aqd-neg">${this.money(r.overdue)} ${__("overdue")}</span> · ${__("{0} invoices", [r.invoices])}`
				: __("{0} invoices, none overdue", [r.invoices]),
			bar: (r) => r.outstanding,
			tone: "navy",
		});

		this.ranked("expenses", d.expense_heads, {
			label: (r) => this.link("Account", r.account, r.account_name),
			value: (r) => this.money(r.amount),
			sub: (r) => __("{0} of expenses", [this.pct(r.share)]),
			bar: (r) => r.amount,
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

		const no_accounts = __("No withholding accounts found. Add them to a Tax Withholding Category, or include \"Withholding\" in the account name.");
		const wh = (key, rows, doctype) => {
			if (!k.wh_configured) return this.section(key).html(this.empty(no_accounts));
			this.ranked(key, rows, {
				label: (r) => this.link(doctype, r.party, r.party_name),
				value: (r) => this.money(r.amount),
				sub: (r) => __("{0} documents", [r.docs]),
				bar: (r) => r.amount,
				tone: "navy",
			});
		};
		wh("wh_customers", d.wh_customers, "Customer");
		wh("wh_suppliers", d.wh_suppliers, "Supplier");
	}

	open_ar() {
		const f = this.get_filters();
		frappe.route_options = { company: f.company, report_date: f.to_date };
		frappe.set_route("query-report", "Accounts Receivable");
	}
}
