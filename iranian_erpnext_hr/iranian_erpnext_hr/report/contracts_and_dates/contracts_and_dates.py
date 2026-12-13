"""What ends soon or is missing for the people the user may see."""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint, getdate

from iranian_erpnext_hr.personnel import dates


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company:
		frappe.throw(_("Choose a company."))
	frappe.get_doc("Company", filters.company).check_permission("select")
	today = getdate()
	employees = frappe.get_list(
		"Employee", filters={"company": filters.company, "status": "Active"}, pluck="name", limit=0
	)
	rows = list(dates.missing(employees, today))
	rows += dates.coming(employees, today, today + timedelta(days=cint(filters.days) or 60))
	if frappe.has_permission("Insurance Contract Row"):
		rows += dates.uncleared(filters.company, today)
	rows.sort(key=lambda row: (getdate(row.date) if row.date else today, row.employee or ""))
	for row in rows:
		row.kind = _(row.kind)
	return columns(), rows


def columns():
	return [
		{"fieldname": "kind", "label": _("What"), "fieldtype": "Data", "width": 230},
		{"fieldname": "date", "label": _("Date"), "fieldtype": "Date", "width": 110},
		{
			"fieldname": "employee",
			"label": _("Employee"),
			"fieldtype": "Link",
			"options": "Employee",
			"width": 140,
		},
		{"fieldname": "employee_name", "label": _("Employee Name"), "fieldtype": "Data", "width": 180},
		{"fieldname": "detail", "label": _("Detail"), "fieldtype": "Data", "width": 160},
		{"fieldname": "doctype", "label": _("Document Type"), "fieldtype": "Data", "hidden": 1},
		{
			"fieldname": "document",
			"label": _("Document"),
			"fieldtype": "Dynamic Link",
			"options": "doctype",
			"width": 230,
		},
	]
