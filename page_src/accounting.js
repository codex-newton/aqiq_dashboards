// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt

frappe.pages["accounting-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Accounting Dashboard"), single_column: true });
	wrapper.dashboard = new AccountingDashboard(page);
};

frappe.pages["accounting-dashboard"].on_page_show = function (wrapper) {
	wrapper.dashboard && wrapper.dashboard.show();
};

class AccountingDashboard extends aqiq_dashboards.Dashboard {
	constructor(page) {
		super(page, { title: __("Accounting"), method: "aqiq_dashboards.api.accounting.get_dashboard_data" });
		this.wh_mode = "customers";
		this.page.set_primary_action(__("Accounts Receivable"), () => this.open_ar(), "list");
		this.on_seg("wh", (v) => {
			this.wh_mode = v;
			this.render_withholding();
		});
	}

	layout() {
		return `
			<div class="aqd-kpis"></div>
			${this.card("ratios", __("Working Capital Health"), __("How fast money comes in and goes out"))}
			<div class="aqd-grid aqd-grid-2-1">
				${this.card("pl", __("Income vs Expenses"), __("From the general ledger, with net profit"), { chart: true, height: 320 })}
				${this.card("expenses", __("Where the Money Goes"), __("Top expense heads in the period"), { chart: true, height: 200 })}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("ar_aging", __("Receivables Ageing"), __("As at the To date, by due date"))}
				${this.card("ap_aging", __("Payables Ageing"), __("As at the To date, by due date"))}
			</div>
			${this.card("debtors", __("Customers with the Highest Debt"), __("Outstanding as at the To date"))}
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("customers", __("Top Customers by Sales"), __("Who brought in the most sales this period"), { chart: true })}
				${this.card("creditors", __("Suppliers We Owe Most"), __("Outstanding as at the To date"), { chart: true })}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("cash", __("Collections vs Payments"), __("Payment Entries in the period"), { chart: true, height: 280 })}
				${this.card("wh", __("Withholding"), __("Tax withheld in the period"), {
					chart: true, actions: this.seg("wh", [["customers", __("By Customers")], ["suppliers", __("On Suppliers")]]),
				})}
			</div>
		`;
	}

	render() {
		const d = this.data;
		const k = d.kpis;

		this.kpis([
			{ label: __("Revenue"), value: this.short(k.income), title: this.money(k.income), foot: this.delta(k.income, k.income_prev), tone: "green", spark: d.pl_trend.income },
			{ label: __("Expenses"), value: this.short(k.expense), title: this.money(k.expense), foot: this.delta(k.expense, k.expense_prev, false), tone: "navy", spark: d.pl_trend.expense },
			{
				label: __("Net Profit"), value: this.short(k.profit), title: this.money(k.profit),
				foot: `${this.delta(k.profit, k.profit_prev)} · ${this.pct(k.margin)} ${__("margin")}`,
				tone: k.profit < 0 ? "red" : "green", spark: d.pl_trend.profit,
			},
			{ label: __("Cash & Bank"), value: this.short(k.cash), title: this.money(k.cash), foot: __("Balance as at the To date"), tone: "blue" },
			{
				label: __("Receivables"), value: this.short(k.receivable), title: this.money(k.receivable),
				foot: k.receivable_overdue ? `<span class="aqd-neg">${this.short(k.receivable_overdue)} ${__("overdue")}</span> · ${__("{0} debtors", [k.debtors])}` : __("Nothing overdue"),
				tone: "blue",
			},
			{
				label: __("Payables"), value: this.short(k.payable), title: this.money(k.payable),
				foot: k.payable_overdue ? `<span class="aqd-neg">${this.short(k.payable_overdue)} ${__("overdue")}</span>` : __("Nothing overdue"),
				tone: "navy",
			},
			{ label: __("Collections"), value: this.short(k.collected), title: this.money(k.collected), foot: this.delta(k.collected, k.collected_prev), tone: "green", spark: d.cash_trend.received },
			{
				label: __("Withheld by Customers"), value: this.short(k.wh_customers), title: this.money(k.wh_customers),
				foot: k.wh_configured ? __("{0} withheld from suppliers", [this.short(k.wh_suppliers)]) : __("No withholding accounts found"),
				tone: "amber",
			},
		]);

		this.gauges("ratios", this.ratio_tiles(d.ratios));

		this.combo("pl", d.pl_trend.labels, [
			{ label: __("Income"), data: d.pl_trend.income, color: this.c("green") },
			{ label: __("Expenses"), data: d.pl_trend.expense, color: this.c("navy") },
			{ label: __("Net Profit"), data: d.pl_trend.profit, type: "line", color: this.c("blue") },
		], { empty_message: __("No income or expense entries in this period") });

		this.donut("expenses", d.expense_heads.map((r) => r.account_name), d.expense_heads.map((r) => flt(r.amount)),
			{ center_label: __("Top heads"), empty_message: __("No expenses in this period") });

		this.aging("ar_aging", d.receivable_aging, k.receivable);
		this.aging("ap_aging", d.payable_aging, k.payable);

		const max_owed = Math.max(0, ...d.top_debtors.map((r) => flt(r.outstanding)));
		this.table("debtors", [
			{ label: __("Customer"), html: (r) => this.link("Customer", r.party, r.party_name) },
			{ label: __("Outstanding"), num: true, html: (r) => `<b>${this.money(r.outstanding)}</b>${this.bar(r.outstanding, max_owed, "red")}` },
			{ label: __("Overdue"), num: true, html: (r) => (flt(r.overdue) ? `<span class="aqd-neg">${this.money(r.overdue)}</span>` : "—") },
			{ label: __("90+ Days"), num: true, html: (r) => (flt(r.d90p) ? `<span class="aqd-neg">${this.money(r.d90p)}</span>` : "—") },
			{ label: __("Oldest"), num: true, html: (r) => (r.oldest_days ? __("{0} days", [r.oldest_days]) : "—") },
			{ label: __("Invoices"), num: true, html: (r) => r.invoices },
			{
				label: __("Credit Limit"), num: true, html: (r) => {
					if (!r.credit_limit) return `<span class="aqd-small">${__("Not set")}</span>`;
					const over = flt(r.outstanding) > flt(r.credit_limit);
					return `${this.money(r.credit_limit)}${over ? `<span class="aqd-pill red">${__("Over")}</span>` : ""}`;
				},
			},
			{ label: __("Sales This Period"), num: true, html: (r) => (r.sales ? `<span class="aqd-pos">${this.money(r.sales)}</span>` : "—") },
		], d.top_debtors, { empty_message: __("No customer balances outstanding") });

		this.hbar("customers", d.top_customers, {
			label: (r) => r.customer_name || r.customer, value: (r) => r.sales, color: this.c("green"),
			format: (v) => this.short(v), click: (r) => this.go_to("Customer", r.customer),
			sub: (r) => `${r.invoices} invoices${r.outstanding > 0 ? ` · ${this.short(r.outstanding)} owed` : ""}`,
		});
		this.hbar("creditors", d.top_creditors, {
			label: (r) => r.party_name || r.party, value: (r) => r.outstanding, color: this.c("navy"),
			format: (v) => this.short(v), click: (r) => this.go_to("Supplier", r.party),
			sub: (r) => (flt(r.overdue) ? `${this.short(r.overdue)} overdue` : "Nothing overdue"),
			empty_message: __("No supplier balances outstanding"),
		});

		this.combo("cash", d.cash_trend.labels, [
			{ label: __("Collected"), data: d.cash_trend.received, color: this.c("green") },
			{ label: __("Paid Out"), data: d.cash_trend.paid, color: this.c("navy") },
		], { empty_message: __("No payments in this period") });

		this.render_withholding();
	}

	render_withholding() {
		if (!this.data) return;
		const k = this.data.kpis;
		const customers = this.wh_mode === "customers";
		const msg = k.wh_configured
			? __("No withholding in this period")
			: __("No withholding accounts found. Add them to a Tax Withholding Category, or include \"Withholding\" in the account name.");
		this.hbar("wh", customers ? this.data.wh_customers : this.data.wh_suppliers, {
			label: (r) => r.party_name || r.party, value: (r) => r.amount, color: this.c("amber"),
			format: (v) => this.short(v), click: (r) => this.go_to(customers ? "Customer" : "Supplier", r.party),
			sub: (r) => `${r.docs} documents`, empty_message: msg,
		});
	}

	open_ar() {
		const f = this.get_filters();
		frappe.route_options = { company: f.company, report_date: f.to_date };
		frappe.set_route("query-report", "Accounts Receivable");
	}
}
