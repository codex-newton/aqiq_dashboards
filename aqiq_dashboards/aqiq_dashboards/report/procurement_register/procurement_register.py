# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Procurement Register
# One line per Purchase Invoice item: received date, our PI number, item,
# quantity and amount inclusive of VAT.
#
# Received date  = posting date of the linked Purchase Receipt; falls back to
#                  the Purchase Invoice posting date (Update Stock invoices or
#                  invoices without a receipt).
# VAT per line   = the invoice's "Add" taxes (category Total / Valuation and
#                  Total) apportioned by the line's share of the invoice net
#                  total. "Deduct" rows (e.g. withholding) are excluded.

import frappe
from frappe import _
from frappe.utils import flt, getdate
from frappe.utils.nestedset import get_descendants_of


def execute(filters=None):
	filters = frappe._dict(filters or {})
	validate_filters(filters)

	columns = get_columns()
	data = get_data(filters)
	chart = get_chart(data)
	summary = get_report_summary(data)

	return columns, data, None, chart, summary


def validate_filters(filters):
	if not filters.get("company"):
		frappe.throw(_("Company is required"))
	if not filters.get("from_date") or not filters.get("to_date"):
		frappe.throw(_("From Date and To Date are required"))
	if getdate(filters.from_date) > getdate(filters.to_date):
		frappe.throw(_("From Date cannot be after To Date"))

	# Script reports bypass User Permissions: apply Company / Supplier / Item Group limits
	from aqiq_dashboards.api.utils import check_access

	v = check_access(
		"Purchase Invoice",
		filters.company,
		supplier=("Supplier", filters.get("supplier")),
		item_group=("Item Group", filters.get("item_group")),
	)
	filters.supplier, filters.item_group = v.supplier, v.item_group


def get_columns():
	return [
		{"label": _("Received Date"), "fieldname": "received_date", "fieldtype": "Date", "width": 110},
		{"label": _("Purchase Invoice"), "fieldname": "purchase_invoice", "fieldtype": "Link", "options": "Purchase Invoice", "width": 170},
		{"label": _("Supplier"), "fieldname": "supplier", "fieldtype": "Link", "options": "Supplier", "width": 180},
		{"label": _("Supplier Inv No"), "fieldname": "bill_no", "fieldtype": "Data", "width": 130},
		{"label": _("Item Code"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 140},
		{"label": _("Item"), "fieldname": "item_name", "fieldtype": "Data", "width": 220},
		{"label": _("Item Group"), "fieldname": "item_group", "fieldtype": "Link", "options": "Item Group", "width": 130},
		{"label": _("Qty"), "fieldname": "qty", "fieldtype": "Float", "width": 90},
		{"label": _("UOM"), "fieldname": "uom", "fieldtype": "Link", "options": "UOM", "width": 80},
		{"label": _("Rate (Excl. VAT)"), "fieldname": "rate", "fieldtype": "Currency", "width": 120},
		{"label": _("Amount (Excl. VAT)"), "fieldname": "net_amount", "fieldtype": "Currency", "width": 140},
		{"label": _("VAT"), "fieldname": "vat_amount", "fieldtype": "Currency", "width": 120},
		{"label": _("Amount (Incl. VAT)"), "fieldname": "gross_amount", "fieldtype": "Currency", "width": 150},
		{"label": _("Purchase Receipt"), "fieldname": "purchase_receipt", "fieldtype": "Link", "options": "Purchase Receipt", "width": 160},
		{"label": _("Return"), "fieldname": "is_return", "fieldtype": "Check", "width": 70},
	]


def get_conditions(filters):
	conditions = [
		"pi.docstatus = 1",
		"pi.company = %(company)s",
		"COALESCE(pr.posting_date, pi.posting_date) BETWEEN %(from_date)s AND %(to_date)s",
	]

	if filters.get("supplier"):
		conditions.append("pi.supplier = %(supplier)s")

	if filters.get("item_code"):
		conditions.append("pii.item_code = %(item_code)s")

	if filters.get("item_group"):
		groups = [filters.item_group] + get_descendants_of("Item Group", filters.item_group)
		filters["item_groups"] = tuple(groups)
		conditions.append("pii.item_group IN %(item_groups)s")

	if not filters.get("include_returns"):
		conditions.append("pi.is_return = 0")

	return " AND ".join(conditions)


def get_data(filters):
	conditions = get_conditions(filters)

	rows = frappe.db.sql(
		f"""
		SELECT
			COALESCE(pr.posting_date, pi.posting_date) AS received_date,
			pi.name AS purchase_invoice,
			pi.supplier,
			pi.bill_no,
			pi.is_return,
			pi.base_net_total,
			pii.item_code,
			pii.item_name,
			pii.item_group,
			pii.qty,
			pii.uom,
			pii.stock_qty,
			pii.stock_uom,
			pii.base_net_rate AS rate,
			pii.base_net_amount AS net_amount,
			pii.purchase_receipt,
			COALESCE(tx.tax_added, 0) AS tax_added
		FROM `tabPurchase Invoice Item` pii
		INNER JOIN `tabPurchase Invoice` pi
			ON pi.name = pii.parent
		LEFT JOIN `tabPurchase Receipt` pr
			ON pr.name = pii.purchase_receipt AND pr.docstatus = 1
		LEFT JOIN (
			SELECT parent, SUM(base_tax_amount_after_discount_amount) AS tax_added
			FROM `tabPurchase Taxes and Charges`
			WHERE parenttype = 'Purchase Invoice'
				AND add_deduct_tax = 'Add'
				AND category IN ('Total', 'Valuation and Total')
			GROUP BY parent
		) tx ON tx.parent = pi.name
		WHERE {conditions}
		ORDER BY received_date, pi.name, pii.idx
		""",
		filters,
		as_dict=True,
	)

	for row in rows:
		share = flt(row.net_amount) / flt(row.base_net_total) if flt(row.base_net_total) else 0
		row.vat_amount = flt(row.tax_added * share, 2)
		row.gross_amount = flt(row.net_amount) + row.vat_amount
		row.pop("tax_added", None)
		row.pop("base_net_total", None)

	return rows


def get_chart(data):
	if not data:
		return None

	totals = {}
	for row in data:
		key = row.item_name or row.item_code
		totals[key] = totals.get(key, 0) + flt(row.gross_amount)

	top = sorted(totals.items(), key=lambda d: d[1], reverse=True)[:10]

	return {
		"data": {
			"labels": [d[0] for d in top],
			"datasets": [{"name": _("Amount (Incl. VAT)"), "values": [flt(d[1], 2) for d in top]}],
		},
		"type": "bar",
		"colors": ["#006eb6"],
		"fieldtype": "Currency",
	}


def get_report_summary(data):
	if not data:
		return []

	net = sum(flt(r.net_amount) for r in data)
	vat = sum(flt(r.vat_amount) for r in data)
	gross = net + vat
	returns = sum(flt(r.gross_amount) for r in data if r.is_return)
	invoices = len({r.purchase_invoice for r in data if not r.is_return})
	suppliers = len({r.supplier for r in data})

	return [
		{"value": invoices, "label": _("Purchase Invoices"), "datatype": "Int", "indicator": "Blue"},
		{"value": suppliers, "label": _("Suppliers"), "datatype": "Int", "indicator": "Blue"},
		{"value": net, "label": _("Net (Excl. VAT)"), "datatype": "Currency", "indicator": "Grey"},
		{"value": vat, "label": _("VAT"), "datatype": "Currency", "indicator": "Orange"},
		{"value": gross, "label": _("Total (Incl. VAT)"), "datatype": "Currency", "indicator": "Green"},
		{"value": returns, "label": _("Returns (Incl. VAT)"), "datatype": "Currency", "indicator": "Red"},
	]
