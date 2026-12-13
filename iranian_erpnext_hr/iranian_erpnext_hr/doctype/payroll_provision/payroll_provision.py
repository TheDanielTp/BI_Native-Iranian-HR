"""A provision for Eid, severance or unused leave on one date (design 11.2). Payroll calculates and submits it;
accounting posts it with a Payroll Posting."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_link_to_form, getdate, now_datetime

from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.posting import draft
from iranian_erpnext_hr.settlement import provisions


class PayrollProvision(Document):
	def validate(self):
		provisions.check(self)
		month = locks.month_on(self.company, getdate(self.provision_date))
		self.payroll_month = month.name if month else None
		if self.docstatus == 0:
			self.calculate_rows()

	def calculate_rows(self):
		rows, problems = provisions.calculate(self)
		self.set("rows", rows)
		self.set("problems", [{"message": message} for message in problems])
		self.number_of_people = len(rows)
		self.total_liability = sum(row["liability"] for row in rows)
		self.total_provided = sum(row["provided"] for row in rows)
		self.total_difference = sum(row["difference"] for row in rows)
		self.calculated_on = now_datetime()

	def before_submit(self):
		if self.problems:
			frappe.throw(
				"<br>".join(row.message for row in self.problems), title=_("The Provision Is Not Complete")
			)
		if later := frappe.db.get_value(
			"Payroll Provision",
			{
				"company": self.company,
				"kind": self.kind,
				"docstatus": 1,
				"provision_date": (">=", self.provision_date),
			},
		):
			frappe.throw(
				_("{0} is on the same date or later.").format(get_link_to_form("Payroll Provision", later))
			)

	def on_submit(self):
		draft.for_document(
			self, "payroll_provision", self.provision_date, {"total_earnings": self.total_difference}
		)

	def before_cancel(self):
		if name := frappe.db.get_value("Payroll Posting", {"payroll_provision": self.name, "docstatus": 1}):
			frappe.throw(
				_("{0} posts this provision. Cancel it first.").format(
					get_link_to_form("Payroll Posting", name)
				)
			)
		if later := frappe.db.get_value(
			"Payroll Provision",
			{
				"company": self.company,
				"kind": self.kind,
				"docstatus": 1,
				"provision_date": (">", self.provision_date),
			},
		):
			frappe.throw(
				_("{0} continues from this one. Cancel it first.").format(
					get_link_to_form("Payroll Provision", later)
				)
			)

	def on_cancel(self):
		draft.delete_for("payroll_provision", self.name)
