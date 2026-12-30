"""A mark on a person's draft slip for whoever approves the month (design 15.4, P10): looked at, or with an open question. It
changes no state and stops nothing."""

import frappe
from frappe import _
from frappe.utils import now_datetime

from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.records import ACTIVE, DRAFT, RECORD

CHECKED, QUESTIONED = "Checked", "Questioned"
NO_MARK = {"review": None, "review_note": None, "reviewed_by": None, "reviewed_on": None}


@frappe.whitelist(methods=["POST"])
def mark(records: str | list, review: str | None = None, note: str | None = None) -> int:
	"""Mark the drafts, or take the mark away. Returns how many."""
	if review and review not in (CHECKED, QUESTIONED):
		frappe.throw(_("Choose Checked or Questioned."))
	note = (note or "").strip()
	if review == QUESTIONED and not note:
		frappe.throw(_("Enter what is still open."))
	values = NO_MARK
	if review:
		values = {
			"review": review,
			"review_note": note or None,
			"reviewed_by": frappe.session.user,
			"reviewed_on": now_datetime(),
		}
	months = {}
	names = frappe.parse_json(records)
	for name in names:
		record = frappe.get_doc(RECORD, name)
		record.check_permission("read")
		if record.payroll_month not in months:
			month = months[record.payroll_month] = frappe.get_doc(locks.MONTH, record.payroll_month)
			month.check_permission("write")
		if record.status != DRAFT or not record.salary_slip:
			frappe.throw(
				_("{0}: only a slip that is not approved yet is marked.").format(record.employee_name)
			)
		frappe.db.set_value(RECORD, name, values)
	return len(names)


def after_calculation(doc, result_before):
	"""Somebody looked at other amounts, so Checked goes. A question stays until it is answered."""
	if doc.review == CHECKED and doc.result != result_before:
		doc.update(NO_MARK)


def counts(payroll_month):
	"""``(checked, questioned, all)`` of the month's slips."""
	marks = frappe.get_all(
		RECORD,
		{"payroll_month": payroll_month, "salary_slip": ("is", "set"), "status": ("in", (DRAFT, ACTIVE))},
		pluck="review",
	)
	return marks.count(CHECKED), marks.count(QUESTIONED), len(marks)
