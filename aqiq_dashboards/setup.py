# Copyright (c) 2026, Aqiq Solutions Limited
# For license information, please see license.txt
#
# Roles for the dashboard pages. Runs on install and after every migrate (hooks.py), and can be
# run on its own: bench --site SITE execute aqiq_dashboards.setup.after_migrate

import frappe

from aqiq_dashboards.api.utils import DASHBOARD_ROLES


def after_install():
	ensure_roles()


def after_migrate():
	ensure_roles()


def ensure_roles():
	for role in sorted(set(DASHBOARD_ROLES.values())):
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)
	frappe.db.commit()
