"""Every day: tell the people of HR what ends within 60 days, and once more within 30."""

from datetime import timedelta

import frappe
from frappe.utils import getdate
from frappe.utils.user import get_users_with_role
from rahparvaz.localization.calendar import format_jalali

from iranian_erpnext_hr.personnel import dates

STAGES = (30, 60)
ROLES = ("HR User", "HR Manager")


def send(today=None):
	today = getdate(today)
	employees = frappe.get_all("Employee", {"status": "Active"}, pluck="name")
	users = {user for role in ROLES for user in get_users_with_role(role)} - {"Administrator", "Guest"}
	for entry in dates.coming(employees, today, today + timedelta(days=max(STAGES))):
		left = (getdate(entry.date) - today).days
		stage = min(days for days in STAGES if left <= days)
		for user in users:
			if frappe.has_permission(entry.doctype, "read", entry.document, user=user):
				remind(user, entry, stage)


def remind(user, entry, stage):
	language = frappe.db.get_value("User", user, "language") or frappe.db.get_default("lang")
	subject = frappe._("{0}: {1} on {2}, in {3} days or less", language).format(
		" - ".join(filter(None, (entry.employee_name, entry.detail))),
		frappe._(entry.kind, language),
		format_jalali(entry.date),
		stage,
	)
	values = {
		"for_user": user,
		"document_type": entry.doctype,
		"document_name": entry.document,
		"subject": subject,
	}
	if not frappe.db.exists("Notification Log", values):
		frappe.get_doc({"doctype": "Notification Log", "type": "Alert", **values}).insert(
			ignore_permissions=True
		)
