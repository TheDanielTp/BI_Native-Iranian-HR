"""Who sees the app's icon on the desk's apps screen."""

import frappe

ROLES = {"HR User", "HR Manager", "Payroll User", "Payroll Manager", "Group HR Viewer", "System Manager"}
# employees reach their own pay and leave through the same tile (design 15.8)
SELF_SERVICE = {"Employee", "Employee Self Service"}


def has_app_permission():
	return frappe.session.user == "Administrator" or bool((ROLES | SELF_SERVICE) & set(frappe.get_roles()))
