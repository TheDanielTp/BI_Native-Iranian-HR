"""The submitted work summaries of a month beside what leave, missions, overtime approvals and attendance propose
(design 12). In a pilot month the two are equal when the attendance is complete; every difference is listed."""

import frappe
from frappe import _
from frappe.utils import cint, getdate

from iranian_erpnext_hr.attendance import propose
from iranian_erpnext_hr.inputs.times import minutes

DAYS = ("days", "paid_leave", "unpaid_leave", "sso_paid_days", "absence", "mission_days", "shift_days")
TIMES = ("overtime", "night", "friday", "holiday", "shortfall", "hourly_leave")
TEXT = ("shift",)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	month = frappe.get_doc("Payroll Month", filters.payroll_month)
	month.check_permission("select")  # the HR roles pick a month without opening it
	frappe.has_permission("Monthly Work Summary", "read", throw=True)
	summaries = frappe.get_all(
		"Monthly Work Summary",
		{
			"payroll_month": month.name,
			"docstatus": 1,
			"correction": 0,
			**({"site": filters.site} if filters.site else {}),
		},
		["name", "site"],
	)
	meta = frappe.get_meta("Monthly Work Row")
	rows, compared, equal = [], 0, 0
	for summary in summaries:
		for entered in frappe.get_all("Monthly Work Row", {"parent": summary.name}, ["*"], order_by="idx"):
			proposed = propose.row(entered.employee, getdate(entered.from_date), getdate(entered.to_date))
			found = differences(entered, proposed)
			compared += 1
			equal += not found
			for field, was, would in found:
				rows.append(
					{
						"summary": summary.name,
						"site": summary.site,
						"employee": entered.employee,
						"employee_name": entered.employee_name,
						"from_date": entered.from_date,
						"column": _(meta.get_label(field)),
						"entered": was,
						"proposed": would,
						"note": proposed["note"],
					}
				)
	summary = [
		{"label": _("Rows"), "value": compared, "datatype": "Int"},
		{"label": _("Equal"), "value": equal, "datatype": "Int", "indicator": "Green"},
		{
			"label": _("Different"),
			"value": compared - equal,
			"datatype": "Int",
			"indicator": "Red" if compared - equal else "Green",
		},
	]
	return columns(), rows, None, None, summary


def differences(entered, proposed):
	found = []
	for field in DAYS:
		if cint(entered.get(field)) != cint(proposed[field]):
			found.append((field, str(cint(entered.get(field))), str(cint(proposed[field]))))
	for field in TIMES:
		if minutes(entered.get(field)) != minutes(proposed[field]):
			found.append((field, entered.get(field) or "0:00", proposed[field] or "0:00"))
	for field in TEXT:
		if (entered.get(field) or "") != (proposed[field] or ""):
			found.append((field, _(entered.get(field) or ""), _(proposed[field] or "")))
	return found


def columns():
	return [
		{
			"fieldname": "summary",
			"label": _("Work Summary"),
			"fieldtype": "Link",
			"options": "Monthly Work Summary",
			"width": 120,
		},
		{
			"fieldname": "site",
			"label": _("Site"),
			"fieldtype": "Link",
			"options": "Payroll Site",
			"width": 110,
		},
		{
			"fieldname": "employee",
			"label": _("Employee"),
			"fieldtype": "Link",
			"options": "Employee",
			"width": 120,
		},
		{"fieldname": "employee_name", "label": _("Employee Name"), "fieldtype": "Data", "width": 150},
		{"fieldname": "from_date", "label": _("From"), "fieldtype": "Date", "width": 100},
		{"fieldname": "column", "label": _("Column"), "fieldtype": "Data", "width": 130},
		{"fieldname": "entered", "label": _("Entered"), "fieldtype": "Data", "width": 90},
		{"fieldname": "proposed", "label": _("Proposed"), "fieldtype": "Data", "width": 90},
		{"fieldname": "note", "label": _("What the Proposal Noticed"), "fieldtype": "Data", "width": 300},
	]
