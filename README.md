## Aqiq Dashboards

Professional dashboards and reports for ERPNext, by Aqiq Solutions Limited.

### Included

| Type | Name | Route |
|---|---|---|
| Page | Executive Dashboard | `/app/executive-dashboard` |
| Page | Procurement Dashboard | `/app/procurement-dashboard` |
| Page | Stock Dashboard | `/app/stock-dashboard` |
| Page | Sales Dashboard | `/app/sales-dashboard` |
| Page | Accounting Dashboard | `/app/accounting-dashboard` |
| Script Report | Procurement Register | `/app/query-report/Procurement Register` |
| Workspace | Aqiq Dashboards | `/app/aqiq-dashboards` |

### Look and feel

- Montserrat throughout; Aqiq blue `#006EB6`, black and white with a touch of green.
- Light / dark toggle on every dashboard. Light is the default; the choice is
  remembered per browser.
- Period toggle on every dashboard, opening on the current month:
  **Daily** = today, **Weekly** = this week (from Monday) to date, **Monthly** = this month to date,
  **Quarterly** = this quarter to date, **Annually** = this year to date. Editing the dates by hand
  switches to **Custom**.
- KPIs compare like with like: vs yesterday, the same days last week / month / quarter / year,
  or for a custom range the same number of days before it.
- Trend charts break the period down one level finer: days for a month, weeks for a
  quarter, months for a year (days for a week); Daily shows the last 14 days for context.
- Full width, the same way as the harvesting dashboard: each page renders into `page.body`,
  lifts the desk container cap, and puts its filter bar inside the body (sticky at the top).
- Visual first: KPI tiles with sparklines, combo trend charts, ranked horizontal bars,
  donuts with share legends, gauges for ratios, segmented ageing bars and a daily
  sales heatmap. Tables are kept only where rows matter (registers, reorders, orders).
- Charts use Chart.js 4.4, loaded from the app (`public/js/lib`) with the CDN as a fallback.
  Numbers and tables render first; charts draw when Chart.js arrives, and a failed load
  never blocks the page.
- Styling is scoped under `.aqd`, so the rest of the desk is unaffected.

### Structure (same pattern as the harvesting dashboard)

Every page folder carries its own complete `.js` and `.css`, which Frappe sends with the
page. There are no `app_include_js` / `app_include_css` hooks and no bundle, so nothing
depends on `bench build` and a stale static file can never break a dashboard.

The shared code lives once in `page_src/` (`_base.js`, `_theme.css`, one file per page).
After editing it, regenerate the page files:

```bash
python3 build_pages.py
```

### Performance

- Every figure is aggregated in SQL (`GROUP BY` / `LIMIT`); document lines are never
  pulled into Python.
- Item-level figures (top items by value and qty, returns, item groups) come from one
  grouped scan; stock movement (issued, received, customer and supplier returns) from
  one ledger scan.
- Each dashboard's result is cached in Redis for 5 minutes per filter set. The refresh
  button on the dashboard rebuilds it.
- A page loads once per visit; returning to it doesn't re-query.
- Tested on MariaDB 10.11 with a year of data (12,000 sales invoices, 36,000 lines,
  47,000 stock ledger entries): 0.3–0.5 s per module dashboard and 1.1 s for the
  Executive dashboard on a cold cache; figures reconcile to the source documents.

### Executive Dashboard

For CEOs, directors and managers (System, Accounts, Sales, Purchase and Stock
Managers). A greeting hero with sales, net profit, cash and receivables; gross
profit, expenses, purchases, stock value, payables and collections; a Business
Pulse chart of sales, purchases and net profit; a **Needs Attention** list
(90+ day debts, customers over credit limit, losses, falling sales or profit,
stock-outs, reorders, negative stock, late supplier and customer deliveries,
overdue bills, slow stock) with links into the right dashboard; health
indicators (DSO, DPO, collection rate, overdue share, gross and net margin,
days of stock cover, return rate); top customers, sales leaders, best sellers,
top suppliers, most procured items, stock by warehouse; receivables and
payables ageing; largest debtors; cash flow. Every figure comes from the same
functions as the module dashboards, and links carry the dates across.

### Procurement Register

One line per Purchase Invoice item: received date, our Purchase Invoice number,
supplier, item code, item, quantity, amount excl. VAT, VAT and amount incl. VAT.

- **Received date** is the linked Purchase Receipt's posting date, falling back
  to the invoice posting date.
- **VAT per line** is the invoice's *Add* taxes apportioned by the line's share
  of the net total. *Deduct* rows such as withholding are excluded.
- Returns (debit notes) are included by default and shown in red.

### Procurement Dashboard

Total purchases, invoices, average invoice, suppliers used, VAT, returns and
return rate, payables outstanding; supplier concentration; purchases vs returns trend; most procured items (value /
qty); spend by item group; top suppliers; most returned items; items on open
Purchase Orders with overdue flags; supplier delivery performance (on-time receipt
rate vs the PO expected date, per supplier); latest register lines. Figures come from the
Procurement Register, so the two always agree. Also shows **purchase price
changes**: items whose average cost per stock unit rose or fell against the
previous period, ranked by cost impact.

### Stock Dashboard

Stock value, stock in / out, transfers, items below reorder level,
negative stock, slow-moving value; in / out / transfers trend; value by warehouse and item
group; fast movers (issued / received); most returned (from customers / to
suppliers); highest stock value; reorder alerts; slow and non-moving stock with
last issue date; days of stock cover.

**Transfers between warehouses / branches**: value and entries (KPI and trend),
top transfer routes (from → to), most transferred items, recent transfers with
who raised them. Company-wide in / out figures leave transfers out so moving
stock doesn't inflate both; with a Warehouse filter, transfers crossing that
warehouse's boundary count as stock in or out for it. Stock reconciliations are
excluded from movement.

### Sales Dashboard

Total sales, invoices, average invoice, customers billed and new customers,
returns and return rate, VAT, receivables and overdue; sales vs returns trend;
daily sales heatmap (always the last 12 months); quotation pipeline and win rate; most
sold items (value / qty); gross profit and margin (net sales less valuation of
stock issued on sales documents); **sales team leaderboard** ranked by the user
who raised each Sales Invoice, with full name and email; sales by item group
and cost center; top customers with
amounts owed; most returned items; pending deliveries on open Sales Orders;
latest sales lines.

### Accounting Dashboard

Revenue, expenses, net profit and margin, cash & bank, receivables, payables,
collections, net VAT payable; working capital health (DSO, DPO, collection rate,
overdue share); income vs expenses trend; P&L summary (revenue, cost of goods sold,
gross profit, operating expenses, net profit); VAT position (output vs input VAT, with
a summary for the return); receivables and payables ageing; 30-day cash outlook (money
due in and out by week); collections vs payments; cash & bank balances by account;
collections by payment mode (M-Pesa, bank, cash); customers with the highest debt;
top customers by sales; suppliers owed most; top expense heads.

- Receivables and payables use the Payment Ledger as at the To date, net of credit
  notes and unallocated payments. The Sales and Procurement dashboards use the same
  net definition. Ageing buckets show open invoices; any unallocated credits are shown
  alongside so the figures add up.
- Cost of goods sold is taken from Expense accounts of type "Cost of Goods Sold".
- VAT comes from submitted Sales and Purchase Invoices (credit and debit notes net off);
  confirm against the VAT return before filing.

### Install

```bash
cd ~/frappe-bench
bench get-app https://github.com/codex-newton/aqiq_dashboards --branch V1.0.0
bench --site <site> install-app aqiq_dashboards
bench --site <site> migrate
bench restart
```

Requires ERPNext v15 or v16.

### License

MIT
