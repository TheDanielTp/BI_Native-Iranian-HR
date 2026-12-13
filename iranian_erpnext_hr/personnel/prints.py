"""What the print formats show besides the document itself."""

import frappe

from iranian_erpnext_hr.personnel import END, terms


def first_order(contract):
	"""The pay agreed with a contract, if the reader may see it."""
	names = frappe.get_all(
		terms.ORDER,
		{"contract": contract.name, "docstatus": 1, "kind": ("!=", END)},
		order_by="effective_from, submitted_on",
		limit=1,
		pluck="name",
	)
	order = frappe.get_doc(terms.ORDER, names[0]) if names else None
	return order if order and order.has_permission("read") else None


def site_title(site):
	return frappe.db.get_value("Payroll Site", site, "title") if site else ""


def department_title(department):
	return frappe.db.get_value("Department", department, "department_name") if department else ""
