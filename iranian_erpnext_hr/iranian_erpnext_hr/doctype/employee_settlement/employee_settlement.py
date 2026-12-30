"""What a person is owed when work ends, when a year is settled, or for a claim of past years (design 11.1). Payroll
calculates and submits it; accounting posts it with a Payroll Posting and pays it with a Payroll Payment."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_link_to_form, now_datetime

from iranian_erpnext_hr.personnel import boarding, guarantees, terms
from iranian_erpnext_hr.posting import draft
from iranian_erpnext_hr.settlement import CLAIM, TERMINATION, run


class EmployeeSettlement(Document):
	def validate(self):
		company = frappe.db.get_value("Employee", self.employee, "company")
		if self.company and self.company != company:
			frappe.throw(_("{0} is not an employee of {1}.").format(self.employee, self.company))
		self.company = company
		if self.purpose != TERMINATION:
			self.reason = None
		elif not self.reason:
			self.reason = reason_of_end(self.employee, self.settlement_date)
		self.validate_eid_change()
		for row in self.lines:
			if not row.amount:
				frappe.throw(_("Row {0}: enter the amount.").format(row.idx))
		if self.docstatus == 0:
			self.payroll_month = run.check_month(self).name

	def validate_eid_change(self):
		if self.purpose == CLAIM or not self.eid_change:
			self.eid_change, self.eid_change_days, self.eid_change_reason = None, 0, None
			return
		if not self.eid_change_days and self.eid_change != "Replace with":
			frappe.throw(_("Enter by how many days the Eid changes."))
		if not (self.eid_change_reason or "").strip():
			frappe.throw(_("Enter why the Eid days of this person change."))

	@frappe.whitelist()
	def calculate(self):
		self.check_permission("write")
		problems = run.calculate(self)
		self.set("problems", [{"message": message} for message in problems])
		self.calculated_on = now_datetime()
		self.save()
		return not problems

	def before_submit(self):
		if self.purpose == TERMINATION:
			boarding.check_exit(self)
		problems = run.calculate(self)
		if problems:
			frappe.throw("<br>".join(problems), title=_("The Settlement Cannot Be Calculated"))
		self.set("problems", [])
		self.calculated_on = now_datetime()

	def on_submit(self):
		run.activate(self)
		if self.purpose == TERMINATION:
			guarantees.remind(self)
		draft.for_document(
			self,
			"employee_settlement",
			self.settlement_date,
			{
				"total_earnings": self.total_earnings,
				"total_deductions": self.total_deductions,
				"total_net_pay": self.net_pay,
			},
		)

	def before_cancel(self):
		if name := frappe.db.get_value("Payroll Posting", {"employee_settlement": self.name, "docstatus": 1}):
			frappe.throw(
				_("{0} posts this settlement. Cancel it first.").format(
					get_link_to_form("Payroll Posting", name)
				)
			)

	def on_cancel(self):
		draft.delete_for("employee_settlement", self.name)
		run.supersede(self)

	def on_trash(self):
		run.supersede(self)


def reason_of_end(employee, day):
	"""Why work ended, as the End order of the last day of work says."""
	left = terms.left_on(employee, day)
	if not left:
		return None
	return frappe.db.get_value(
		"Personnel Order",
		{"employee": employee, "docstatus": 1, "kind": "End", "last_day": left},
		"end_reason",
	)
