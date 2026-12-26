"""Tasks when somebody starts and leaves (design 15.11). HRMS keeps the lists and makes a project with tasks of them; this
suggests the usual tasks for a template and checks the exit tasks before a termination is settled."""

import frappe
from frappe import _
from frappe.utils import getdate

from iranian_erpnext_hr.personnel import terms

SEPARATION = "Employee Separation"
OFF, WARN, REFUSE = "Off", "Warn", "Refuse"


def onboarding_tasks():
	return (
		(_("Medical check before the first day"), 0, ""),
		(_("Copies of the identity, education and military service documents"), 0, ""),
		(_("Bank account and Sheba for the wages"), 0, ""),
		(_("Employment contract signed by both sides"), 0, ""),
		(_("Hire order, insurance status and tax status entered"), 0, ""),
		(
			_("Registration with the Social Security Organization"),
			15,
			_(
				"Within 15 days by the regulation on insurance lists as it was in 2016. Check the period in force."
			),
		),
		(_("Employment guarantee received and recorded"), 0, ""),
		(_("Goods, access and work clothes handed over"), 0, ""),
	)


def separation_tasks():
	"""Only what comes before the settlement: the company may let open tasks stop it. The leaving date reaches the insurance
	list from the End order, and the settlement itself says which guarantees are still held."""
	return (
		(_("End order"), 0, ""),
		(_("Work, documents and passwords handed over"), 0, ""),
		(_("Goods and work clothes taken back"), 0, ""),
		(_("Access to buildings and systems closed"), 0, ""),
	)


TASKS = {
	"Employee Onboarding Template": onboarding_tasks,
	"Employee Separation Template": separation_tasks,
}


@frappe.whitelist()
def usual_tasks(doctype: str) -> list[dict]:
	"""Rows for a template. The company changes, removes and assigns them."""
	if doctype not in TASKS:
		frappe.throw(_("{0} has no usual tasks.").format(_(doctype)))
	frappe.has_permission(doctype, "write", throw=True)
	return [
		{"activity_name": title, "begin_on": 0, "duration": days, "description": description}
		for title, days, description in TASKS[doctype]()
	]


def check_exit(doc):
	"""A termination ``before_submit``: whether the exit tasks are done, as strictly as the company chose."""
	control = frappe.db.get_value("Payroll Company Settings", doc.company, "exit_tasks_control") or OFF
	if control == OFF or not (problem := open_exit_tasks(doc.employee, doc.settlement_date)):
		return
	title = _("Exit Tasks")
	if control == REFUSE:
		frappe.throw(problem, title=title)
	frappe.msgprint(problem, title=title, indicator="orange")


def open_exit_tasks(employee, day):
	name = frappe.db.get_value("Employee", employee, "employee_name")
	found = frappe.get_all(
		SEPARATION,
		{
			"employee": employee,
			"docstatus": 1,
			"boarding_begins_on": (">=", terms.hired_on(employee, getdate(day))),
		},
		["name", "project", "boarding_status"],
		order_by="boarding_begins_on desc",
		limit=1,
	)
	if not found:
		return _("{0} has no submitted Employee Separation with the exit tasks.").format(name)
	if found[0].boarding_status == "Completed":
		return None
	tasks = frappe.get_all(
		"Task",
		{"project": found[0].project or "", "status": ("not in", ("Completed", "Cancelled"))},
		pluck="subject",
		order_by="creation",
	)
	return _("The exit tasks of {0} are not finished ({1}): {2}").format(
		name, found[0].name, ", ".join(frappe.utils.escape_html(task) for task in tasks)
	)
