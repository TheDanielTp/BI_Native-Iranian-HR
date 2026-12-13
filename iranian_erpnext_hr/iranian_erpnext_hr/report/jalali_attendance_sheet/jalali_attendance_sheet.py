"""The days of a month, person by person, as the proposed work summary sees them (design 12)."""

import frappe
from frappe import _
from rahparvaz.localization.calendar import to_jalali

from iranian_erpnext_hr.attendance import propose

CONTEXT = "Attendance Sheet"
CODES = {
	propose.MISSION: "M",
	propose.PRESENT: "P",
	propose.ABSENT: "A",
	propose.CODE["paid_leave"]: "L",
	propose.CODE["unpaid_leave"]: "U",
	propose.CODE["sso_paid_days"]: "S",
	propose.REST: "R",
	propose.HOLIDAY: "H",
}
TOTALS = (propose.PRESENT, propose.ABSENT, propose.CODE["paid_leave"], propose.MISSION)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	month = frappe.get_doc("Payroll Month", filters.payroll_month)
	month.check_permission("select")  # the HR roles pick a month without opening it
	frappe.has_permission("Employee", "read", throw=True)
	days = (month.end_date - month.start_date).days + 1
	rows = []
	for employee, site, first, last in propose.people_of(month.name, filters.site):
		row = {
			"employee": employee,
			"employee_name": frappe.get_cached_value("Employee", employee, "employee_name"),
			"site": site,
		}
		for entry in propose.days_of(employee, first, last):
			code = _(CODES[entry.kind], context=CONTEXT)
			if entry.kind in (propose.REST, propose.HOLIDAY) and entry.clocked.worked:
				code += "+"
			row[f"day_{to_jalali(entry.date).day}"] = code
			if entry.kind in TOTALS:
				row[entry.kind] = row.get(entry.kind, 0) + 1
		rows.append(row)
	legend = ", ".join(f"{_(code, context=CONTEXT)}: {_(kind)}" for kind, code in CODES.items())
	return columns(days), rows, _("{0}. + means worked.").format(legend)


def columns(days):
	return [
		{
			"fieldname": "employee",
			"label": _("Employee"),
			"fieldtype": "Link",
			"options": "Employee",
			"width": 120,
		},
		{"fieldname": "employee_name", "label": _("Employee Name"), "fieldtype": "Data", "width": 160},
		{
			"fieldname": "site",
			"label": _("Site"),
			"fieldtype": "Link",
			"options": "Payroll Site",
			"width": 110,
		},
		*[
			{
				"fieldname": f"day_{day}",
				"label": str(day),
				"fieldtype": "Data",
				"width": 42,
				"align": "center",
			}
			for day in range(1, days + 1)
		],
		*[{"fieldname": kind, "label": _(kind), "fieldtype": "Int", "width": 80} for kind in TOTALS],
	]
