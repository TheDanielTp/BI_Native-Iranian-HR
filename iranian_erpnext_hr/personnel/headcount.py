"""Compare a new contract, or a job requisition, with the headcount that the parent company approved."""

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
	control = control_of(contract.company)
	if control == OFF or contract.kind == BOARD_MEMBER or contract.renews:
		return
	approval = latest_approval(contract.company, contract.from_date)
	contract.headcount_approval = approval.name if approval else None
	tell(
		control,
		exceeded(
			contract,
			approval,
			active_contracts(contract),
			1,
			_("{0} has no row for this contract."),
			_("{0}, row {1}: {2} people are approved, and this contract makes it {3}."),
		),
	)


def check_requisition(requisition, wanted, others):
	"""Called when a job requisition is approved (design 15.11). ``wanted`` are its open places, ``others`` one entry for each
	open place of the other approved requisitions. ``requisition`` has the fields of a contract."""
	control = control_of(requisition.company)
	if control == OFF or not wanted:
		return
	tell(
		control,
		exceeded(
			requisition,
			latest_approval(requisition.company, requisition.from_date),
			staying(requisition.company, requisition.from_date) + others,
			wanted,
			_(
				"{0} has no row for this requisition. Check its work site, kind of contract and staff category."
			),
			_(
				"{0}, row {1}: {2} people are approved. With the open places of all requisitions it would be {3}."
			),
		),
	)


def control_of(company):
	return frappe.db.get_value("Payroll Company Settings", company, "headcount_control") or OFF


def tell(control, problems):
	if not problems:
		return
	title = _("Headcount Not Approved")
	if control == REFUSE:
		frappe.throw("<br>".join(problems), title=title)
	frappe.msgprint("<br>".join(problems), title=title, indicator="orange")


def exceeded(asked, approval, occupied, number, no_row, too_many):
	if not approval:
		return [_("{0} has no submitted Headcount Approval.").format(asked.company)]
	rows = [row for row in approval.rows if covers(row, asked)]
	if not rows:
		return [no_row.format(approval.name)]
	problems = []
	for row in rows:
		total = sum(covers(row, entry) for entry in occupied) + number
		if total > row.number:
			problems.append(too_many.format(approval.name, row.idx, row.number, total))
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


def staying(company, day):
	"""The people who take a place on a coming day, each once. A contract that only runs out by then may be renewed, so it
	still counts; one that somebody ended does not."""
	today, day = min(getdate(), getdate(day)), getdate(day)
	people = {}
	for row in frappe.get_all(
		CONTRACT,
		{"company": company, "docstatus": 1, "kind": ("!=", BOARD_MEMBER), "from_date": ("<=", day)},
		["employee", "to_date", "ended_on", *DIMENSIONS.values()],
		order_by="from_date",
	):
		if (not row.to_date or getdate(row.to_date) >= today) and (
			not row.ended_on or getdate(row.ended_on) >= day
		):
			people[row.employee] = row
	return list(people.values())
