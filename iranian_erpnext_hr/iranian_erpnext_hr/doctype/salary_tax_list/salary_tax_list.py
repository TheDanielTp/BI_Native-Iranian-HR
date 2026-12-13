"""The salary tax list of a month and tax workshop (design 10.2). It is built from the calculation records each time it
is saved, and kept as it was once submitted."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from iranian_erpnext_hr.filing import CHECKED, CORRECTION, MAIN, TAX_LIST, state, tax
from iranian_erpnext_hr.filing import common as c

TOTALS = (*tax.COLUMNS.values(), "pay", "deducted", "taxable", "tax")


class SalaryTaxList(Document):
	def validate(self):
		c.check_header(self)
		self.tax_workshop_id = (self.tax_workshop_id or "").strip()
		self.year, self.month = c.jalali(self.payroll_month)
		if self.kind == MAIN:
			self.list_number = 0
		elif self.docstatus == 0:
			self.list_number = 1 + frappe.db.count(
				TAX_LIST,
				{"payroll_month": self.payroll_month, "docstatus": 1, "kind": CORRECTION, **self.key()},
			)
		self.build()

	def key(self):
		return {"tax_workshop_id": self.tax_workshop_id or ""}

	def build(self):
		rows, problems = tax.build(self)
		self.set("rows", rows)
		self.set("problems", [{"message": message} for message in problems])
		self.number_of_people = len(rows)
		for field in TOTALS:
			source = "total_pay" if field == "pay" else field
			self.set(f"total_{field}", sum(row[source] for row in rows))
		self.total_exempt = sum(row[field] for row in rows for field in dict.fromkeys(tax.EXEMPT.values()))
		self.built_on = now_datetime()

	def before_submit(self):
		state.check_main_unique(self, self.key())
		if self.problems:
			frappe.throw(
				"<br>".join(row.message for row in self.problems), title=_("The List Is Not Complete")
			)
		self.status = CHECKED

	def before_cancel(self):
		state.refuse_cancel(self)

	@frappe.whitelist()
	def accept(self, accepted_on: str, acceptance_number: str):
		return state.accept(self, accepted_on, acceptance_number)
