"""Who sees the app's icon on the desk's apps screen."""

import frappe

ROLES = {"HR User", "HR Manager", "Payroll User", "Payroll Manager", "Group HR Viewer", "System Manager"}


def has_app_permission():
	return frappe.session.user == "Administrator" or bool(ROLES & set(frappe.get_roles()))
