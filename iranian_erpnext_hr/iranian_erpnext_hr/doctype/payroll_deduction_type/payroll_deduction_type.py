import frappe
from frappe import _
from frappe.model.document import Document

from iranian_erpnext_hr.personnel import names


class PayrollDeductionType(Document):
	"""What the deduction plans of one kind have in common: the pay items, who gets the money, and the limits."""

	def autoname(self):
		self.name = names.company_name(self)

	def validate(self):
		self.check_item("deduction_item", "Deduction")
		self.check_item("employer_item", "Employer Contribution")

	def check_item(self, field, needed):
		item = self.get(field)
		if not item:
			return
		if frappe.get_cached_value("Salary Component", item, "type") != needed:
			frappe.throw(
				_("{0} needs a pay item of the type {1}.").format(_(self.meta.get_label(field)), _(needed))
			)
		if frappe.db.exists("Payroll Policy Item", {"salary_component": item, "docstatus": 1}):
			frappe.throw(
				_("{0} is calculated by the payroll policy. Choose or make another pay item.").format(item)
			)
