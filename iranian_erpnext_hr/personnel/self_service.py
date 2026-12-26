"""One desk page where an employee sees their own pay, leave, missions, loans and requests, with Jalali dates (design 12).

Everything is read with the employee's own permissions, so the page shows nothing the documents would not show.
"""

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.localization.calendar import format_jalali, to_jalali

from iranian_erpnext_hr.attendance import leave
from iranian_erpnext_hr.inputs import plans

ROWS = 12


def jalali(day):
	return format_jalali(day) if day else ""


def month_of(day):
	day = to_jalali(getdate(day))
	return f"{day.year}/{day.month:02d}"


def listed(doctype, fields, filters=None, order_by="creation desc"):
	"""The user's own documents; a document type the user may not read gives an empty list."""
	if not frappe.has_permission(doctype, "read"):
		return []
	return frappe.get_list(doctype, filters=filters or {}, fields=fields, order_by=order_by, limit=ROWS)


@frappe.whitelist()
def overview() -> dict:
	employee = frappe.db.get_value(
		"Employee",
		{"user_id": frappe.session.user},
		["name", "employee_name", "company", "designation", "iban"],
		as_dict=True,
	)
	if not employee:
		frappe.throw(_("Your user is not linked to an employee."))
	frappe.get_doc("Employee", employee.name).check_permission("read")
	mine = {"employee": employee.name}
	currency = frappe.get_cached_value("Company", employee.company, "default_currency")
	return {
		"employee": {
			"name": employee.name,
			"employee_name": employee.employee_name,
			"company": employee.company,
			"designation": employee.designation,
			"iban": f"…{employee.iban[-4:]}" if employee.iban else "",
		},
		"currency": currency,
		"today": jalali(getdate()),
		"slips": [
			{"name": row.name, "month": month_of(row.start_date), "net_pay": row.net_pay}
			for row in listed(
				"Salary Slip",
				["name", "start_date", "net_pay"],
				{**mine, "docstatus": 1},
				order_by="start_date desc",
			)
		],
		"leave_balance": leave.balance(employee.name, employee.company, getdate()),
		"leaves": [
			{**row, "from_date": jalali(row.from_date), "to_date": jalali(row.to_date)}
			for row in listed(
				"Leave Application",
				["name", "leave_type", "from_date", "to_date", "total_leave_days", "status"],
				mine,
			)
		],
		"hourly": [
			{**row, "leave_date": jalali(row.leave_date)}
			for row in listed(
				"Hourly Leave", ["name", "leave_date", "from_time", "to_time", "docstatus"], mine
			)
		],
		"missions": [
			{**row, "from_date": jalali(row.from_date), "to_date": jalali(row.to_date)}
			for row in listed(
				"Mission Order", ["name", "from_date", "to_date", "days", "destination", "docstatus"], mine
			)
		],
		"loans": [
			{**row, "balance": plans.balance_of(frappe.get_cached_doc(plans.PLAN, row.name))}
			for row in listed(
				plans.PLAN, ["name", "deduction_type", "total", "status"], {**mine, "docstatus": 1}
			)
		],
		"requests": [
			{**row, "requested_on": jalali(row.requested_on)}
			for row in listed(
				"Employee Change Request", ["name", "requested_on", "status", "docstatus"], mine
			)
		],
	}
