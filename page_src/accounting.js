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
		this.page.set_primary_action(__("Accounts Receivable"), () => this.open_report("Accounts Receivable"), "list");
		this.page.set_secondary_action(__("Profit and Loss"), () => this.open_report("Profit and Loss Statement"));
	}

	layout() {
		return `
			<div class="aqd-kpis"></div>
			${this.card("ratios", __("Working Capital Health"), __("How fast money comes in and goes out"))}
			<div class="aqd-grid aqd-grid-2-1">
				${this.card("pl", __("Income vs Expenses"), __("From the general ledger, with net profit"), { chart: true, height: 320, trend: true })}
				${this.card("pnl", __("Profit & Loss Summary"), __("From revenue to net profit"), { chart: true })}
			</div>
			<div class="aqd-grid aqd-grid-2-1">
				${this.card("vat", __("VAT Position"), __("Output VAT on sales vs input VAT on purchases"), { chart: true, height: 280, trend: true })}
				${this.card("vat_summary", __("VAT Summary"), __("For the selected period"))}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("ar_aging", __("Receivables Ageing"), __("As at the To date, by due date"))}
				${this.card("ap_aging", __("Payables Ageing"), __("As at the To date, by due date"))}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("outlook", __("Cash Outlook"), __("Open invoices falling due over the next 30 days"), { chart: true, height: 280 })}
				${this.card("cash", __("Collections vs Payments"), __("Payment Entries"), { chart: true, height: 280, trend: true })}
			</div>
			<div class="aqd-grid aqd-grid-1-1">
				${this.card("cash_accounts", __("Cash & Bank Balances"), __("By account, as at the To date"), { chart: true })}
				${this.card("modes", __("Collections by Payment Mode"), __("M-Pesa, bank, cash and others"), { chart: true, height: 200 })}
			</div>
			${this.card("debtors", __("Customers with the Highest Debt"), __("Outstanding as at the To date"))}
			<div class="aqd-grid aqd-grid-1-1-1">
				${this.card("customers", __("Top Customers by Sales"), __("Who brought in the most sales"), { chart: true })}
				${this.card("creditors", __("Suppliers We Owe Most"), __("Outstanding as at the To date"), { chart: true })}
				${this.card("expenses", __("Where the Money Goes"), __("Top expense heads"), { chart: true, height: 200 })}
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
				label: k.vat_net >= 0 ? __("Net VAT Payable") : __("Net VAT Refundable"),
				value: this.short(Math.abs(k.vat_net)), title: this.money(k.vat_net),
				foot: this.delta(k.vat_net, k.vat_net_prev, false), tone: "amber", spark: d.vat_trend.net,
			},
		]);

		this.gauges("ratios", this.ratio_tiles(d.ratios));

		this.combo("pl", d.pl_trend.labels, [
			{ label: __("Income"), data: d.pl_trend.income, color: this.c("green") },
			{ label: __("Expenses"), data: d.pl_trend.expense, color: this.c("navy") },
			{ label: __("Net Profit"), data: d.pl_trend.profit, type: "line", color: this.c("blue") },
		], { empty_message: __("No income or expense entries in this period") });

		const p = d.pnl;
		const pnl_rows = [
			{ label: __("Revenue"), value: p.revenue, tone: "green" },
			{ label: __("Cost of goods sold"), value: p.cogs, tone: "navy" },
			{ label: __("Gross profit"), value: p.gross_profit, tone: p.gross_profit < 0 ? "red" : "blue" },
			{ label: __("Operating expenses"), value: p.operating_expenses, tone: "slate" },
			{ label: __("Net profit"), value: p.net_profit, tone: p.net_profit < 0 ? "red" : "green" },
		];
		this.hbar("pnl", p.revenue || p.operating_expenses ? pnl_rows : [], {
			label: (r) => r.label, value: (r) => r.value, colors: (r) => this.c(r.tone),
			format: (v) => this.short(v),
			sub: (r) => (p.revenue ? `${((r.value / p.revenue) * 100).toFixed(1)}% of revenue` : ""),
			empty_message: __("No income or expense entries in this period"),
		});

		this.combo("vat", d.vat_trend.labels, [
			{ label: __("Output VAT"), data: d.vat_trend.output, color: this.c("blue") },
			{ label: __("Input VAT"), data: d.vat_trend.input, color: this.c("navy") },
			{ label: __("Net"), data: d.vat_trend.net, type: "line", color: this.c("amber") },
		], { empty_message: __("No VAT in this period") });
		this.render_vat_summary();

		this.aging("ar_aging", d.receivable_aging, k.receivable);
		this.aging("ap_aging", d.payable_aging, k.payable);

		this.combo("outlook", d.outlook.labels.map((l) => __(l)), [
			{ label: __("Due to us"), data: d.outlook.in, color: this.c("green") },
			{ label: __("We owe"), data: d.outlook.out, color: this.c("navy") },
		], { empty_message: __("Nothing falling due") });

		this.combo("cash", d.cash_trend.labels, [
			{ label: __("Collected"), data: d.cash_trend.received, color: this.c("green") },
			{ label: __("Paid Out"), data: d.cash_trend.paid, color: this.c("navy") },
		], { empty_message: __("No payments in this period") });

		this.hbar("cash_accounts", d.cash_accounts, {
			label: (r) => r.account_name, value: (r) => r.balance,
			colors: (r) => (flt(r.balance) < 0 ? this.c("red") : r.account_type === "Cash" ? this.c("green") : this.c("blue")),
			format: (v) => this.short(v), click: (r) => this.go_to("Account", r.account),
			sub: (r) => r.account_type, empty_message: __("No bank or cash accounts with a balance"),
		});

		this.donut("modes", d.payment_modes.labels, d.payment_modes.values,
			{ center_label: __("Collected"), empty_message: __("No collections in this period") });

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
			empty_message: __("No sales in this period"),
		});
		this.hbar("creditors", d.top_creditors, {
			label: (r) => r.party_name || r.party, value: (r) => r.outstanding, color: this.c("navy"),
			format: (v) => this.short(v), click: (r) => this.go_to("Supplier", r.party),
			sub: (r) => (flt(r.overdue) ? `${this.short(r.overdue)} overdue` : "Nothing overdue"),
			empty_message: __("No supplier balances outstanding"),
		});
		this.donut("expenses", d.expense_heads.map((r) => r.account_name), d.expense_heads.map((r) => flt(r.amount)),
			{ center_label: __("Top heads"), empty_message: __("No expenses in this period") });
	}

	render_vat_summary() {
		const k = this.data.kpis;
		const payable = k.vat_net >= 0;
		this.section("vat_summary").html(`
			<div class="aqd-vat">
				<div class="aqd-vat-row"><span>${__("Output VAT (sales)")}</span><b>${this.money(k.vat_output)}</b></div>
				<div class="aqd-vat-row"><span>${__("Input VAT (purchases)")}</span><b>− ${this.money(k.vat_input)}</b></div>
				<div class="aqd-vat-row total ${payable ? "due" : "refund"}">
					<span>${payable ? __("Net VAT payable") : __("Net VAT refundable")}</span>
					<b>${this.money(Math.abs(k.vat_net))}</b>
				</div>
				<div class="aqd-small">${__("From submitted invoices, credit and debit notes netted off. Confirm against your VAT return before filing.")}</div>
			</div>`);
	}

	open_report(name) {
		const f = this.get_filters();
		frappe.route_options = name === "Accounts Receivable"
			? { company: f.company, report_date: f.to_date }
			: { company: f.company, period_start_date: f.from_date, period_end_date: f.to_date, filter_based_on: "Date Range" };
		frappe.set_route("query-report", name);
	}
}
