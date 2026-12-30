import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from iranian_erpnext_hr.hrms_adapter import seams, structure
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import approval, names, terms


class PayrollCompanySettings(Document):
	def validate(self):
		names.check_company(self, "default_site")
		names.check_company(self, "overpayment_type")
		self.check_monthly_run()
		self.check_guarantee_accounts()
		if self.has_value_changed("enabled"):
			self.refuse_switch_during_payroll()
		if self.enabled:
			seams.check()

	def check_guarantee_accounts(self):
		names.check_company(self, "guarantee_account", "guarantee_contra_account")
		for field in ("guarantee_account", "guarantee_contra_account"):
			account = self.get(field)
			if account and not frappe.db.get_value("Account", account, "is_memorandum"):
				frappe.throw(_("{0} is not a memorandum account.").format(account))
		if self.guarantee_account and self.guarantee_account == self.guarantee_contra_account:
			frappe.throw(_("The two accounts of guarantees are the same."))

	def check_monthly_run(self):
		if self.live_from:
			self.live_from = PayrollMonth.of(self.live_from).start
		if (self.net_multiple or 0) < 1:
			self.net_multiple = 1
		if self.has_value_changed("live_from") and not self.is_new():
			self.keep_closed_months()

	def keep_closed_months(self):
		"""A month that was closed as a trial has no posting and no lists, and gets none later."""
		if self.live_from and (
			name := frappe.db.get_value(
				locks.MONTH,
				{"company": self.company, "status": locks.CLOSED, "start_date": (">=", self.live_from)},
			)
		):
			frappe.throw(_("{0} is already closed as a trial.").format(name))

	def on_update(self):
		if self.order_approval == approval.TWO_STEPS:
			approval.ensure_workflow()
		if self.enabled:
			structure.ensure_structure(self.company)
			self.assign_structure()

	def assign_structure(self):
		"""Personnel orders submitted before payroll was switched on have no assignment yet. HRMS pays nobody without one."""
		for employee in terms.in_force(self.company, getdate()):
			structure.assign(employee, terms.first_order_date(employee))

	def on_trash(self):
		self.refuse_switch_during_payroll()

	def refuse_switch_during_payroll(self):
		"""A draft made by one set of rules must not be submitted by the other."""
		if frappe.db.exists("Salary Slip", {"company": self.company, "docstatus": 0}):
			frappe.throw(_("{0} has draft salary slips. Submit or delete them first.").format(self.company))
