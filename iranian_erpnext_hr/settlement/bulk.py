"""Yearly settlements for everybody at once (design 11.1): drafts that payroll checks and submits."""

import frappe
from frappe import _
from frappe.utils import getdate

from iranian_erpnext_hr.settlement import SETTLEMENT, YEARLY


@frappe.whitelist()
def make_yearly(company: str, settlement_date: str) -> list:
	"""A calculated draft for each person employed on the date who has none for the date yet."""
	frappe.has_permission(SETTLEMENT, "create", throw=True)
	day = getdate(settlement_date)
	people = frappe.get_all(
		"Employee",
		filters={"company": company, "date_of_joining": ("<=", day)},
		fields=["name", "relieving_date"],
		order_by="name",
	)
	names = []
	for person in people:
		if person.relieving_date and getdate(person.relieving_date) < day:
			continue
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
