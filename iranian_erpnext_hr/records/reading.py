"""The stored calculations for reports and payslips. Nothing is calculated again, and the rights of the reader apply."""

import frappe
from frappe import _
from rahparvaz.localization.calendar import MONTH_NAMES

from iranian_erpnext_hr.payroll.calculation import jalali
from iranian_erpnext_hr.records import ACTIVE, DRAFT, LINE, RECORD, store
from iranian_erpnext_hr.records.history import MONTH


def month_of(filters):
	"""The month a report was asked for, if the user may see it."""
	if not filters.payroll_month:
		frappe.throw(_("Choose a month."))
	month = frappe.get_doc(MONTH, filters.payroll_month)
	month.check_permission("read")
	return month


def records_of(payroll_month, site=None, employee=None):
	"""One record for each salary slip that the user may see, by site and name, with its ``lines``."""
	filters = {
		"payroll_month": payroll_month,
		"salary_slip": ("is", "set"),
		"status": ("in", (DRAFT, ACTIVE)),
	}
	if site:
		filters["site"] = site
	if employee:
		filters["employee"] = employee
	fields = [
		"name",
		"employee",
		"employee_name",
		"site",
		"salary_slip",
		"status",
		"notes",
		"review",
		"review_note",
	]
	records = frappe.get_list(
		RECORD,
		filters,
		[*fields, "total_earnings", "total_deductions", "net_pay", "total_employer"],
		order_by="site, employee_name, employee",
		limit=0,
	)
	lines = {}
	for line in frappe.get_all(
		LINE,
		{"parent": ("in", [record.name for record in records] or [""]), "parenttype": RECORD},
		["parent", "side", "salary_component", "amount", "site", "belongs_to", "reference"],
		order_by="parent, idx",
	):
		lines.setdefault(line.parent, []).append(line)
	for record in records:
		record.lines = lines.get(record.name, [])
	return records


def month_title(payroll_month):
	year, month = jalali(payroll_month)
	return f"{_(MONTH_NAMES[month - 1])} {year}"


def money(fieldname, label, width=130):
	return {
		"fieldname": fieldname,
		"label": label,
		"fieldtype": "Currency",
		"options": "currency",
		"width": width,
	}


def person_columns():
	return [
		{
			"fieldname": "employee",
			"label": _("Employee"),
			"fieldtype": "Link",
			"options": "Employee",
			"width": 130,
		},
		{"fieldname": "employee_name", "label": _("Employee Name"), "fieldtype": "Data", "width": 170},
		{
			"fieldname": "site",
			"label": _("Work Site"),
			"fieldtype": "Link",
			"options": "Payroll Site",
			"width": 150,
		},
	]


def person_fields(record):
	return {
		"employee": record.employee,
		"employee_name": record.employee_name,
		"site": record.site,
		"currency": "IRR",
	}


def result_of(record):
	return store.read(record.name)
