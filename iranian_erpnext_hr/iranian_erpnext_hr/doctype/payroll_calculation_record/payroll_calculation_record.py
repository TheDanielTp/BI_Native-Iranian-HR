import frappe
from frappe import _
from frappe.model.document import Document

from iranian_erpnext_hr.records import store
from iranian_erpnext_hr.snapshot import messages


class PayrollCalculationRecord(Document):
	"""What one person's month was calculated from, and how. Written by ``records.store`` only."""


@frappe.whitelist()
def explain(salary_slip: str) -> dict:
	"""Every line of a salary slip in words, for whoever may see the slip."""
	slip = frappe.get_doc("Salary Slip", salary_slip)
	slip.check_permission("read")
	name = frappe.db.get_value(
		"Payroll Calculation Record",
		{"salary_slip": salary_slip, "status": ("in", ("Draft", "Active"))},
		["name", "notes"],
		as_dict=True,
	)
	if not name:
		frappe.throw(_("There is no calculation for {0}.").format(salary_slip))
	_snapshot, result = store.read(name.name)
	return {
		"lines": [
			{
				"side": _(line.side.title()),
				"item": line.item,
				"amount": line.amount,
				"site": line.site,
				"explanation": messages.explanation(line),
			}
			for line in result.lines
		],
		"notes": (name.notes or "").splitlines(),
	}
