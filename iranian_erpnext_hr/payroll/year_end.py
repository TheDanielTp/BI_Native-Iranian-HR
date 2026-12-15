"""What payroll still owes the books before rahparvaz closes a fiscal year (design 15.4, I2).

rahparvaz calls ``year_end_problems`` through its ``rahparvaz_year_end_checks`` hook before every step of a Year End
Closing, so also before the temporary closing; each text it returns stops the step. Unpaid wages are not a problem: wages
payable is a balance the next year carries.
"""

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.localization.calendar import format_jalali

from iranian_erpnext_hr.hrms_adapter.switch import is_enabled
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.settlement import provisions

POSTED_OR_LATER = (locks.POSTED, locks.FILED, locks.CLOSED)


def year_end_problems(doc):
	if not is_enabled(doc.company):
		return []
	from rahparvaz.year_end.closing import year_dates

	start, end, _next = year_dates(doc)
	return [
		*months(doc.company, start, end),
		*settlements(doc.company, start, end),
		*provision_problems(doc.company, start, end),
	]


def months(company, start, end):
	"""Every payroll month of the year that is not a trial is Posted or later."""
	found = []
	for name in frappe.get_all(
		locks.MONTH,
		{"company": company, "start_date": ("between", (start, end))},
		pluck="name",
		order_by="start_date",
	):
		month = frappe.get_doc(locks.MONTH, name)
		if not month.is_trial and month.status not in POSTED_OR_LATER:
			found.append(
				_("The payroll month {0} is {1}. Post it before the year is closed.").format(
					name, _(month.status)
				)
			)
	return found


def posted(field, name):
	return frappe.db.exists("Payroll Posting", {field: name, "docstatus": 1})


def settlements(company, start, end):
	found = []
	for row in frappe.get_all(
		"Employee Settlement",
		{"company": company, "settlement_date": ("between", (start, end)), "docstatus": ("<", 2)},
		["name", "docstatus", "employee_name"],
	):
		if row.docstatus == 0:
			found.append(_("The settlement {0} of {1} is a draft.").format(row.name, row.employee_name))
		elif not posted("employee_settlement", row.name):
			found.append(_("The settlement {0} of {1} is not posted.").format(row.name, row.employee_name))
	return found


def provision_problems(company, start, end):
	"""Provisions of the year are posted, and each kind the company provides for has one in the year's last month."""
	found = []
	for row in frappe.get_all(
		"Payroll Provision",
		{"company": company, "provision_date": ("between", (start, end)), "docstatus": ("<", 2)},
		["name", "docstatus"],
	):
		if row.docstatus == 0:
			found.append(_("The provision {0} is a draft.").format(row.name))
		elif not posted("payroll_provision", row.name):
			found.append(_("The provision {0} is not posted.").format(row.name))
	last = max(getdate(start), PayrollMonth.of(getdate(end)).start)
	for kind in provisions.SETTING:
		if provisions.setting(company, kind) == provisions.OFF:
			continue
		if not frappe.db.exists(
			"Payroll Provision",
			{"company": company, "kind": kind, "docstatus": 1, "provision_date": ("between", (last, end))},
		):
			found.append(
				_("There is no {0} provision from {1} to {2}.").format(
					_(kind), format_jalali(last), format_jalali(end)
				)
			)
	return found
