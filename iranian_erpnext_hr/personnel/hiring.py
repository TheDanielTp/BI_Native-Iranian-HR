"""From a job requisition to the contract that fills it (design 15.11). HRMS has the requisition, opening, applicant and
offer; this checks the requisition against the approved headcount and closes it when its places are filled."""

import frappe
from frappe import _
from frappe.utils import getdate

from iranian_erpnext_hr.personnel import headcount, names
from iranian_erpnext_hr.personnel.terms import CONTRACT

REQUISITION = "Job Requisition"
APPROVED, FILLED = "Open & Approved", "Filled"
# the fields of a requisition by the names a contract gives them
FIELDS = {
	"department": "department",
	"ir_site": "site",
	"ir_contract_kind": "kind",
	"ir_staff_category": "staff_category",
}
CHECKED = ("status", "company", "no_of_positions", "expected_by", *FIELDS)


def validate(doc, method=None):
	"""Job Requisition ``validate``."""
	names.check_company(doc, "ir_site", "department")
	if doc.ir_site and not doc.ir_staff_category:
		doc.ir_staff_category = frappe.db.get_value("Payroll Site", doc.ir_site, "staff_category")
	before = doc.get_doc_before_save()
	changed = not before or any(before.get(field) != doc.get(field) for field in CHECKED)
	if doc.status == APPROVED and changed and not doc.flags.reopened:
		headcount.check_requisition(as_contract(doc), places(doc), others(doc))


def as_contract(requisition):
	today = getdate()
	return frappe._dict(
		{field: requisition.get(name) for name, field in FIELDS.items()},
		company=requisition.company,
		from_date=max(getdate(requisition.expected_by or today), today),
	)


def places(requisition):
	"""How many of its places are still open."""
	return max((requisition.no_of_positions or 0) - hired(requisition.name), 0)


def hired(requisition):
	if not requisition:
		return 0
	return len(
		set(frappe.get_all(CONTRACT, {"job_requisition": requisition, "docstatus": 1}, pluck="employee"))
	)


def others(doc):
	found = frappe.get_all(
		REQUISITION,
		{"company": doc.company, "status": APPROVED, "name": ("!=", doc.name or "")},
		["name", "company", "expected_by", "no_of_positions", *FIELDS],
	)
	return [as_contract(row) for row in found for _place in range(places(row))]


# ---- the contract


def requisition_of(employee):
	"""The approved requisition behind the Job Offer the employee was made from."""
	step = frappe.db.get_value("Employee", employee, "job_offer")
	for doctype, field in (
		("Job Offer", "job_applicant"),
		("Job Applicant", "job_title"),
		("Job Opening", "job_requisition"),
	):
		step = step and frappe.db.get_value(doctype, step, field)
	return step if step and frappe.db.get_value(REQUISITION, step, "status") == APPROVED else None


def check_contract(contract):
	"""Contract ``validate``."""
	if contract.renews:
		contract.job_requisition = None
	if not contract.job_requisition:
		return
	company, status = frappe.db.get_value(REQUISITION, contract.job_requisition, ["company", "status"])
	if company != contract.company:
		frappe.throw(_("{0} is a requisition of another company.").format(contract.job_requisition))
	if status != APPROVED:
		frappe.throw(
			_("The requisition {0} is {1}, so nobody can be hired for it.").format(
				contract.job_requisition, _(status)
			)
		)


def fill(contract):
	"""Contract ``on_submit``: the requisition is filled with its last place."""
	if not contract.job_requisition:
		return
	requisition = frappe.get_doc(REQUISITION, contract.job_requisition)
	if requisition.status == APPROVED and not places(requisition):
		requisition.update({"status": FILLED, "completed_on": getdate()})
		requisition.save(ignore_permissions=True)


def reopen(contract):
	"""Contract ``on_cancel``."""
	if not contract.job_requisition:
		return
	requisition = frappe.get_doc(REQUISITION, contract.job_requisition)
	if requisition.status == FILLED and places(requisition):
		requisition.update({"status": APPROVED, "completed_on": None, "time_to_fill": None})
		requisition.flags.reopened = True  # these places were approved already
		requisition.save(ignore_permissions=True)
