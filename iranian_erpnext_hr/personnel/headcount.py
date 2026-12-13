"""Compare a new contract with the headcount that the parent company approved."""

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.localization.calendar import to_jalali

from iranian_erpnext_hr.personnel import BOARD_MEMBER
from iranian_erpnext_hr.personnel.terms import CONTRACT

APPROVAL = "Headcount Approval"
OFF, WARN, REFUSE = "Off", "Warn", "Refuse"
# row of the approval -> field of the contract; an empty cell covers all
DIMENSIONS = {
	"department": "department",
	"site": "site",
	"contract_kind": "kind",
	"staff_category": "staff_category",
}


def latest_approval(company, day):
	names = frappe.get_all(
		APPROVAL,
		{"company": company, "docstatus": 1, "year": ("<=", to_jalali(day).year)},
		order_by="year desc, approved_on desc, creation desc",
		limit=1,
		pluck="name",
	)
	return frappe.get_doc(APPROVAL, names[0]) if names else None


def check(contract):
	"""Called when a contract is submitted. A renewal keeps the headcount as it is."""
	control = frappe.db.get_value("Payroll Company Settings", contract.company, "headcount_control") or OFF
	if control == OFF or contract.kind == BOARD_MEMBER or contract.renews:
		return
	approval = latest_approval(contract.company, contract.from_date)
	contract.headcount_approval = approval.name if approval else None
	problems = exceeded(contract, approval)
	if not problems:
		return
	title = _("Headcount Not Approved")
	if control == REFUSE:
		frappe.throw("<br>".join(problems), title=title)
	frappe.msgprint("<br>".join(problems), title=title, indicator="orange")


def exceeded(contract, approval):
	if not approval:
		return [_("{0} has no submitted Headcount Approval.").format(contract.company)]
	rows = [row for row in approval.rows if covers(row, contract)]
	if not rows:
		return [_("{0} has no row for this contract.").format(approval.name)]
	active = active_contracts(contract)
	problems = []
	for row in rows:
		number = sum(covers(row, entry) for entry in active) + 1
		if number > row.number:
			problems.append(
				_("{0}, row {1}: {2} people are approved, and this contract makes it {3}.").format(
					approval.name, row.idx, row.number, number
				)
			)
	return problems


def covers(row, contract):
	return all(
		not row.get(cell) or row.get(cell) == contract.get(field) for cell, field in DIMENSIONS.items()
	)


def active_contracts(contract):
	"""The other people with a contract on the first day of the new one, each once."""
	day = getdate(contract.from_date)
	people = {}
	for row in frappe.get_all(
		CONTRACT,
		{
			"company": contract.company,
			"docstatus": 1,
			"name": ("!=", contract.name),
			"employee": ("!=", contract.employee),
			"kind": ("!=", BOARD_MEMBER),
			"from_date": ("<=", day),
		},
		["employee", "to_date", "ended_on", *DIMENSIONS.values()],
	):
		if all(not last or getdate(last) >= day for last in (row.to_date, row.ended_on)):
			people[row.employee] = row
	return list(people.values())
