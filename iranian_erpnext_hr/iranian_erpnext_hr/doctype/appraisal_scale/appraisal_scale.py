import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from iranian_erpnext_hr.personnel import names


class AppraisalScale(Document):
	"""What the scores of an appraisal bring, as the company decides."""

	def autoname(self):
		self.name = names.company_name(self)

	def validate(self):
		scores = [flt(row.from_score) for row in self.rows]
		if len(set(scores)) != len(scores):
			frappe.throw(_("Two rows begin with the same score."))
		for row in self.rows:
			if flt(row.raise_rate) < 0 or flt(row.amount) < 0 or flt(row.amount) != int(flt(row.amount)):
				frappe.throw(
					_("Row {0}: enter a percentage and a whole amount of zero or more.").format(row.idx)
				)
		self.rows.sort(key=lambda row: -flt(row.from_score))
		for number, row in enumerate(self.rows, 1):
			row.idx = number
