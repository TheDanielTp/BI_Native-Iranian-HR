"""Design 15.11: policies from before the question on service in the group did not count it, and the rights that the exit tasks
and the lists from an appraisal need."""

import frappe

from iranian_erpnext_hr.setup import permissions
from iranian_erpnext_hr.snapshot import choices


def execute():
	for name in frappe.get_all(
		"Payroll Policy", {"docstatus": ("!=", 0), "group_service": ("is", "not set")}, pluck="name"
	):
		frappe.db.set_value(
			"Payroll Policy", name, "group_service", choices.GROUP_NOT_COUNTED, update_modified=False
		)
	permissions.open_hr_documents()
