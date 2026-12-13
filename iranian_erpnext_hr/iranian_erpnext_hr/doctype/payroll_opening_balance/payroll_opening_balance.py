import frappe
from frappe import _
from frappe.model.document import Document

from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.records import history

MONEY = ("taxable", "tax", "eid_exempt", "non_cash_exempt", "rounding")


class PayrollOpeningBalance(Document):
	"""What was paid and taxed in the tax year before this system took over."""

	def validate(self):
		self.company = frappe.db.get_value("Employee", self.employee, "company")
		month = PayrollMonth.of(self.from_date)
		self.from_date = month.start
		for field in MONEY:
			value = self.get(field) or 0
			if value < 0 or value != int(value):
				frappe.throw(_("{0} must be a whole number of rials.").format(_(self.meta.get_label(field))))
		if not 0 <= (self.tax_months or 0) <= month.month - 1:
			frappe.throw(_("Before {0} the tax year has at most {1} months.").format(month, month.month - 1))
		if self.taxable and not self.tax_months:
			frappe.throw(_("Enter how many months the taxable pay covers."))
		first, last = month.tax_year
		if other := frappe.db.get_value(
			self.doctype,
			{
				"employee": self.employee,
				"docstatus": ("<", 2),
				"from_date": ("between", (first, last)),
				"name": ("!=", self.name or ""),
			},
		):
			frappe.throw(_("{0} is already the opening balance of this person and year.").format(other))
		if history.records_of(self.employee, first, month.start):
			frappe.throw(_("An earlier month of this tax year was calculated here already."))

	def on_submit(self):
		self.tell_months()

	def on_cancel(self):
		self.tell_months()

	def tell_months(self):
		last = PayrollMonth.of(self.from_date).tax_year[1]
		locks.terms_changed(self, self.employee, self.company, self.from_date, last, never_back=True)
