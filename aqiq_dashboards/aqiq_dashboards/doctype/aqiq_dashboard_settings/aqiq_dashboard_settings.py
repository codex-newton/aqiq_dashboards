# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class AqiqDashboardSettings(Document):
	def validate(self):
		seen = set()
		for row in self.petty_cash_accounts:
			acc = frappe.db.get_value("Account", row.account, ["is_group", "root_type"], as_dict=True)
			if not acc:
				continue
			if acc.is_group:
				frappe.throw(_("Row {0}: {1} is a group account; pick the account itself").format(row.idx, frappe.bold(row.account)))
			if acc.root_type != "Asset":
				frappe.throw(_("Row {0}: {1} is not an asset (cash) account").format(row.idx, frappe.bold(row.account)))
			key = (row.account, row.user or "")
			if key in seen:
				frappe.throw(_("Row {0}: {1} is listed twice for the same user").format(row.idx, frappe.bold(row.account)))
			seen.add(key)
			if flt(row.float_amount) < 0 or flt(row.alert_below) < 0:
				frappe.throw(_("Row {0}: Float and Alert Below cannot be negative").format(row.idx))
