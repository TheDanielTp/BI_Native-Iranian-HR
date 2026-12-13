"""Payroll Entry of a company with Iranian payroll. Its Payroll Month makes it and works with it; by hand nothing is possible."""

import frappe
from frappe import _
from frappe.utils import get_link_to_form

from iranian_erpnext_hr.hrms_adapter import seams
from iranian_erpnext_hr.hrms_adapter.switch import is_enabled
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.month import validate_whole_month
from iranian_erpnext_hr.posting import draft


class PayrollEntryExtension:
	def validate(self):
		if is_enabled(self.company):
			seams.check()
			validate_whole_month(self.start_date, self.end_date)
			if self.salary_slip_based_on_timesheet or self.payroll_frequency != "Monthly":
				frappe.throw(_("Iranian payroll is monthly and is not based on timesheets."))
		super().validate()

	def validate_payroll_payable_account(self):
		"""HRMS wants an account of type Payable. The accounts will come from the company's account sets."""
		if not is_enabled(self.company):
			return super().validate_payroll_payable_account()
		account = frappe.db.get_value(
			"Account", self.payroll_payable_account, ["company", "is_group", "disabled"], as_dict=True
		)
		if not account or account.company != self.company or account.is_group or account.disabled:
			frappe.throw(
				_("The payroll payable account must be an active ledger account of {0}.").format(self.company)
			)

	@frappe.whitelist()
	def fill_employee_details(self) -> list[dict] | None:
		self._refuse_by_hand()
		return super().fill_employee_details()

	@frappe.whitelist(methods=["POST"])
	def create_salary_slips(self) -> None:
		"""HRMS calls this when the entry is submitted. The month makes the slips, one person at a time."""
		if not is_enabled(self.company):
			return super().create_salary_slips()
		self._refuse_by_hand()
		self.db_set("salary_slips_created", 1)

	@frappe.whitelist(methods=["POST"])
	def submit_salary_slips(self) -> None:
		self._refuse_by_hand()
		return super().submit_salary_slips()

	def _refuse_by_hand(self):
		locks.only_by_month(self)

	@frappe.whitelist()
	def make_bank_entry(self, for_withheld_salaries: bool = False):
		if not is_enabled(self.company):
			return super().make_bank_entry(for_withheld_salaries)
		frappe.throw(
			_("Wages of {0} are paid with a Payroll Payment, not with a bank entry.").format(self.company)
		)

	def delete_linked_salary_slips(self):
		if not is_enabled(self.company):
			return super().delete_linked_salary_slips()
		draft.delete(self.name)
		super().delete_linked_salary_slips()

	def cancel(self):
		"""HRMS cancels a large entry in the background. Here the month is already there."""
		if not is_enabled(self.company):
			return super().cancel()
		return self._cancel()


def refuse_cancel_when_posted(doc, method=None):
	if is_enabled(doc.company) and (posting := draft.find(doc.name, docstatus=1)):
		frappe.throw(
			_("This payroll is posted. Cancel {0} first.").format(
				get_link_to_form("Payroll Posting", posting)
			)
		)
