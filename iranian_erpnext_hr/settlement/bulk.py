"""Yearly settlements for everybody at once (design 11.1): drafts that payroll checks and submits."""

import frappe
from frappe import _
from frappe.utils import getdate

from iranian_erpnext_hr.personnel import terms
from iranian_erpnext_hr.settlement import SETTLEMENT, YEARLY


def employed(company, day):
	"""The people of a company who work there on a day; somebody who left and came back is one of them again."""
	people = frappe.get_all(
		"Employee",
		filters={"company": company, "date_of_joining": ("<=", day)},
		fields=["name"],
		order_by="name",
	)
	return [person for person in people if (terms.left_on(person.name, day) or day) >= day]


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
