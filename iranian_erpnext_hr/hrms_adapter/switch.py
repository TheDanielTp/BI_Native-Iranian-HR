"""Which companies use Iranian payroll. Every extension asks here first; other companies keep the HRMS behaviour."""

import frappe


def is_enabled(company):
	return bool(company and frappe.db.get_value("Payroll Company Settings", company, "enabled", cache=True))
