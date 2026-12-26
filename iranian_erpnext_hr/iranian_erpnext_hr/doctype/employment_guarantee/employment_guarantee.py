import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from iranian_erpnext_hr.personnel import guarantees


class EmploymentGuarantee(Document):
	"""A cheque or promissory note the company keeps from an employee, until it is given back or collected."""

	def validate(self):
		self.company = frappe.db.get_value("Employee", self.employee, "company")
		if (
			self.contract
			and frappe.db.get_value("Employment Contract", self.contract, "employee") != self.employee
		):
			frappe.throw(_("{0} is a contract of another person.").format(self.contract))
		if (self.amount or 0) < 0 or self.amount != int(self.amount or 0):
			frappe.throw(_("The amount must be a whole number of rials."))
		if getdate(self.received_on) > getdate():
			frappe.throw(_("The day it was received is in the future."))
		self.check_repeated()

	def check_repeated(self):
		if self.number and (
			other := frappe.db.get_value(
				self.doctype,
				{
					"company": self.company,
					"kind": self.kind,
					"number": self.number,
					"status": guarantees.HELD,
					"docstatus": ("<", 2),
					"name": ("!=", self.name or ""),
				},
				["name", "employee_name"],
				as_dict=True,
			)
		):
			frappe.msgprint(
				_("{0} of {1} has the same number.").format(other.name, other.employee_name),
				indicator="orange",
				alert=True,
			)

	@frappe.whitelist()
	def release(self, status: str, day: str, note: str | None = None) -> None:
		self.check_permission("submit")
		guarantees.release(self, status, day, note)

	@frappe.whitelist()
	def take_back(self) -> None:
		self.check_permission("submit")
		guarantees.take_back(self)

	@frappe.whitelist()
	def make_voucher(self) -> str:
		"""For accounting: whoever may enter a voucher makes it, as a draft."""
		self.check_permission("read")
		frappe.has_permission("Journal Entry", "create", throw=True)
		if self.docstatus != 1:
			frappe.throw(_("Submit the guarantee first."))
		return guarantees.make_voucher(self).name

	def on_cancel(self):
		self.db_set("status", guarantees.CANCELLED)
