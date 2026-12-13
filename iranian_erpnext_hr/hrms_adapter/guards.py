"""HRMS documents that calculate by their own rules are refused for a company with Iranian payroll."""

import frappe
from frappe import _

from iranian_erpnext_hr.hrms_adapter import structure
from iranian_erpnext_hr.hrms_adapter.switch import is_enabled

# HRMS document -> what is used instead
REPLACED = {
	"Arrear": "Payroll Recalculation",
	"Payroll Correction": "Payroll Recalculation",
	"Gratuity": "Employee Settlement",
	"Overtime Slip": "Monthly Work Summary",
	"Salary Withholding": "Payroll Payment",
	"Employee Benefit Application": "Payroll Item Batch",
	"Employee Benefit Claim": "Payroll Item Batch",
	"Employee Promotion": "Personnel Order",
	"Employee Transfer": "Personnel Order",
}


def refuse_replaced(doc, method=None):
	company = doc.company or frappe.db.get_value("Employee", doc.get("employee"), "company")
	if is_enabled(company):
		frappe.throw(
			_("{0} is not used in {1}: Iranian payroll has {2} instead.").format(
				_(doc.doctype), company, _(REPLACED[doc.doctype])
			)
		)


def only_own_structure(doc, method=None):
	if is_enabled(doc.company) and doc.salary_structure != structure.structure_name(doc.company):
		frappe.throw(
			_("Employees of {0} are assigned to the salary structure {1} only.").format(
				doc.company, structure.structure_name(doc.company)
			)
		)
