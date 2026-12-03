// Copyright (c) 2026, Aqiq Solutions Limited
// For license information, please see license.txt

frappe.ui.form.on("Aqiq Dashboard Settings", {
	setup(frm) {
		frm.set_query("account", "petty_cash_accounts", () => ({ filters: { is_group: 0, root_type: "Asset" } }));
		frm.set_query("user", "petty_cash_accounts", () => ({ filters: { enabled: 1, user_type: "System User" } }));
	},
	refresh(frm) {
		frm.add_custom_button(__("Open Admin Dashboard"), () => frappe.set_route("admin-dashboard"));
	},
});
