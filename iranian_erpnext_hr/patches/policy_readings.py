"""Design 15.9: a policy from before the questions on single readings was calculated with what the engine did then, so it
gets those answers. A new policy answers them itself."""

import frappe

from iranian_erpnext_hr.snapshot import choices


def execute():
	for name in frappe.get_all("Payroll Policy", pluck="name"):
		values = frappe.db.get_value("Payroll Policy", name, list(choices.EARLIER_ANSWERS), as_dict=True)
		missing = {
			field: answer for field, answer in choices.EARLIER_ANSWERS.items() if not values.get(field)
		}
		if missing:
			frappe.db.set_value("Payroll Policy", name, missing, update_modified=False)
