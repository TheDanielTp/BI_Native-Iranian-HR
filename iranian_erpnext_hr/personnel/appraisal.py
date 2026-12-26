"""What an appraisal proposes (design 15.11). A company's scale turns the final score into a percentage for an order run or an
amount for an item batch. A person checks what is listed, and nothing changes pay before that document is submitted."""

import frappe
from frappe import _
from frappe.utils import flt


def check(doc):
	"""A document that names a cycle also names a scale, both of its company."""
	if not doc.appraisal_cycle:
		doc.appraisal_scale = None
		return
	if not doc.appraisal_scale:
		frappe.throw(_("Choose the Appraisal Scale."))
	for doctype, name in (("Appraisal Cycle", doc.appraisal_cycle), ("Appraisal Scale", doc.appraisal_scale)):
		if frappe.db.get_value(doctype, name, "company") != doc.company:
			frappe.throw(_("{0} {1} does not belong to {2}.").format(_(doctype), name, doc.company))


class Results:
	"""The scores of a cycle and what the scale says about them."""

	def __init__(self, company, cycle, scale):
		self.scores = {
			row.employee: row
			for row in frappe.get_all(
				"Appraisal",
				{"company": company, "appraisal_cycle": cycle, "docstatus": 1},
				["name", "employee", "final_score"],
			)
		}
		self.rows = sorted(
			frappe.get_cached_doc("Appraisal Scale", scale).rows, key=lambda row: -flt(row.from_score)
		)

	def of(self, employee):
		"""``(row of the scale or None, note)``"""
		found = self.scores.get(employee)
		if not found:
			return None, _("No submitted appraisal")
		row = next((row for row in self.rows if flt(row.from_score) <= flt(found.final_score)), None)
		parts = (_("Appraisal {0}: {1}").format(found.name, f"{flt(found.final_score):g}"), row and row.label)
		return row, " - ".join(filter(None, parts))
