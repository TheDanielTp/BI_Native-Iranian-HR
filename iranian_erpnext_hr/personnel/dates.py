"""What has to be done about people and contracts soon, or is overdue."""

from datetime import timedelta

import frappe
from frappe.utils import getdate

from iranian_erpnext_hr.personnel import END, LABOUR_SUPPLY, terms

CONTRACT_ENDS, PROBATION_ENDS, CHILD_ENDS = "Contract Ends", "Probation Ends", "Child Allowance Ends"
NO_CONTRACT, NO_ORDER, NO_STATUS, HAS_LEFT = (
	"No Valid Contract",
	"No Personnel Order",
	"Insurance or Tax Status Missing",
	"Has Left but Is Active",
)
NOT_CLEARED = "Contract Row Without Clearance"


def entry(kind, date, doctype, name, employee=None, employee_name=None, detail=None):
	return frappe._dict(
		kind=kind,
		date=date,
		doctype=doctype,
		document=name,
		employee=employee,
		employee_name=employee_name,
		detail=detail,
	)


def coming(employees, first, last):
	"""Contracts, probations and child allowances that end in a period. ``employees`` are Employee names."""
	between = ("between", (first, last))
	if not employees:
		return
	for field, kind in (("to_date", CONTRACT_ENDS), ("probation_until", PROBATION_ENDS)):
		for row in frappe.get_all(
			terms.CONTRACT,
			{"docstatus": 1, "employee": ("in", employees), field: between, "ended_on": ("is", "not set")},
			["name", "employee", "employee_name", f"{field} as date"],
		):
			following = kind == CONTRACT_ENDS and terms.contract_on(
				row.employee, getdate(row.date) + timedelta(days=1)
			)
			if not following:
				yield entry(kind, row.date, terms.CONTRACT, row.name, row.employee, row.employee_name)
	names = {}
	for row in frappe.get_all(
		"Employee Dependant",
		{"parenttype": "Employee", "parent": ("in", employees), "for_child": 1, "to_date": between},
		["parent", "person_name", "to_date"],
	):
		if row.parent not in names:
			names[row.parent] = frappe.db.get_value("Employee", row.parent, "employee_name")
		yield entry(
			CHILD_ENDS, row.to_date, "Employee", row.parent, row.parent, names[row.parent], row.person_name
		)


def missing(employees, today):
	"""Active people whom payroll cannot pay, or would not pay any more."""
	today = getdate(today)
	for name in employees:
		person = frappe.get_doc("Employee", name)
		if person.status != "Active":
			continue

		def found(kind, date=None, person=person):
			return entry(kind, date, "Employee", person.name, person.name, person.employee_name)

		order = terms.order_on(name, today)
		if not order:
			if getdate(person.date_of_joining) <= today:
				yield found(NO_ORDER)
			continue
		if order.kind == END:
			yield found(HAS_LEFT, order.effective_from - timedelta(days=1))
			continue
		contract = terms.contract_on(name, today)
		if not contract:
			yield found(NO_CONTRACT, today)
		if not (person.ir_insurance_periods and person.ir_tax_periods) and not (
			contract and contract.kind == LABOUR_SUPPLY
		):
			yield found(NO_STATUS)


def uncleared(company, today):
	"""Contract rows that ended without a clearance (مفاصاحساب)."""
	for row in frappe.get_list(
		"Insurance Contract Row",
		filters={"company": company, "clearance_status": ("!=", "Issued"), "to_date": ("<", today)},
		fields=["name", "to_date", "clearance_status"],
		limit=0,
	):
		yield entry(
			NOT_CLEARED,
			row.to_date,
			"Insurance Contract Row",
			row.name,
			detail=frappe._(row.clearance_status),
		)
