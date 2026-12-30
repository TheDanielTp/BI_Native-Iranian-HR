"""Yearly settlements for everybody at once (design 11.1): drafts that payroll checks and submits."""

import frappe
from frappe import _
from frappe.utils import flt, getdate

from iranian_erpnext_hr.personnel import terms
from iranian_erpnext_hr.settlement import CLAIM, SETTLEMENT, YEARLY

IN_BACKGROUND_ABOVE = 30


def employed(company, day):
	"""The people of a company who work there on a day; somebody who left and came back is one of them again."""
	people = frappe.get_all(
		"Employee",
		filters={"company": company, "date_of_joining": ("<=", day)},
		fields=["name"],
		order_by="name",
	)
	return [person for person in people if (terms.left_on(person.name, day) or day) >= day]


@frappe.whitelist(methods=["POST"])
def start_yearly(company: str, settlement_date: str) -> bool:
	"""From the list of settlements. Returns whether it is done in the background."""
	frappe.has_permission(SETTLEMENT, "create", throw=True)
	return now_or_later(
		make_yearly,
		len(employed(company, getdate(settlement_date))),
		company=company,
		settlement_date=settlement_date,
	)


@frappe.whitelist(methods=["POST"])
def start_eid_change(names: str | list, change: str, days: float, reason: str) -> bool:
	"""The same change of the Eid days for the chosen drafts."""
	names = frappe.parse_json(names)
	check_drafts(names)  # here, since nobody reads what goes wrong in the background
	if not flt(days) and change != "Replace with":
		frappe.throw(_("Enter by how many days the Eid changes."))
	return now_or_later(change_eid, len(names), names=names, change=change, days=flt(days), reason=reason)


def now_or_later(step, people, **arguments):
	if people <= IN_BACKGROUND_ABOVE:
		step(**arguments)
		return False
	frappe.enqueue(step, queue="long", timeout=3600, enqueue_after_commit=True, **arguments)
	return True


def check_drafts(names):
	for name in names:
		doc = frappe.get_doc(SETTLEMENT, name)
		doc.check_permission("write")
		if not doc.docstatus.is_draft():
			frappe.throw(_("{0} is not a draft.").format(name))
		if doc.purpose == CLAIM:
			frappe.throw(_("{0} has no Eid.").format(name))


def change_eid(names, change, days, reason):
	"""All of them, or none."""
	check_drafts(names)
	for name in names:
		doc = frappe.get_doc(SETTLEMENT, name)
		doc.update({"eid_change": change, "eid_change_days": days, "eid_change_reason": reason})
		doc.calculate()


@frappe.whitelist()
def make_yearly(company: str, settlement_date: str) -> list:
	"""A calculated draft for each person employed on the date who has none for the date yet."""
	frappe.has_permission(SETTLEMENT, "create", throw=True)
	day = getdate(settlement_date)
	names = []
	for person in employed(company, day):
		if frappe.db.exists(
			SETTLEMENT,
			{"employee": person.name, "purpose": YEARLY, "settlement_date": day, "docstatus": ("<", 2)},
		):
			continue
		doc = frappe.get_doc(
			{"doctype": SETTLEMENT, "employee": person.name, "purpose": YEARLY, "settlement_date": day}
		).insert()
		doc.calculate()
		names.append(doc.name)
	if names:
		frappe.msgprint(_("{0} yearly settlements are ready to be checked.").format(len(names)), alert=True)
	return names
