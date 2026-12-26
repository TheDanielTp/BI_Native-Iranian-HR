"""Design 15.10: the plans that were there before the status get theirs. None of them waits for a payment."""

import frappe

from iranian_erpnext_hr.inputs import plans


def execute():
	for name, docstatus in frappe.get_all(plans.PLAN, fields=["name", "docstatus"], as_list=True):
		if docstatus == 1:
			status = plans.status_of(frappe.get_doc(plans.PLAN, name))
		else:
			status = plans.CANCELLED if docstatus == 2 else plans.REQUESTED
		frappe.db.set_value(plans.PLAN, name, "status", status, update_modified=False)
