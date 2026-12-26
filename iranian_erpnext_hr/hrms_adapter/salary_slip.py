"""Salary Slip of a company with Iranian payroll: HRMS keeps the document, the engine decides the amounts."""

import frappe
from frappe import _
from frappe.utils import flt

from iranian_erpnext_hr.engine.result import DEDUCTION, EARNING, EMPLOYER
from iranian_erpnext_hr.hrms_adapter import calculation, seams
from iranian_erpnext_hr.hrms_adapter.switch import is_enabled
from iranian_erpnext_hr.inputs import plans
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.month import PayrollMonth, validate_whole_month
from iranian_erpnext_hr.records import store

TABLES = {EARNING: "earnings", DEDUCTION: "deductions", EMPLOYER: "employer_contributions"}


class SalarySlipExtension:
	def validate(self):
		if is_enabled(self.company):
			seams.check()
			validate_whole_month(self.start_date, self.end_date)
			self.flags.calculation = calculation.calculate(self)
			self.ir_outdated = 0
		super().validate()

	def get_working_days_details(self, lwp=None, for_preview=0, lwp_days_corrected=None):
		if not is_enabled(self.company):
			return super().get_working_days_details(lwp, for_preview, lwp_days_corrected)
		segments = self.flags.calculation.snapshot.segments
		self.total_working_days = PayrollMonth.of(self.start_date).days
		self.payment_days = sum(entry.paid_days for segment in segments for entry in segment.work)
		self.leave_without_pay = sum(segment.days for segment in segments) - self.payment_days
		self.absent_days = 0

	def calculate_net_pay(self, skip_tax_breakup_computation: bool = False):
		if not is_enabled(self.company):
			return super().calculate_net_pay(skip_tax_breakup_computation)
		result = self.flags.calculation.result
		if self.docstatus.is_submitted():
			self._refuse_changed_amounts(result)
		for side, table in TABLES.items():
			self._set_rows(table, result.by_item(side))
		self.gross_pay = result.total(EARNING)
		self.base_gross_pay = flt(self.gross_pay * flt(self.exchange_rate), self.precision("base_gross_pay"))
		self.set_net_pay()

	def _set_rows(self, table, amounts):
		"""Rows keep their identity while the items stay the same, so saving twice changes nothing."""
		if [row.salary_component for row in self.get(table)] != list(amounts):
			self.set(table, [])
			for item in amounts:
				self.append(table, {"salary_component": item})
		for row in self.get(table):
			abbr = frappe.get_cached_value("Salary Component", row.salary_component, "salary_component_abbr")
			amount = amounts[row.salary_component]
			# the flags are off whatever the Salary Component says: they would make HRMS change or skip the amount
			row.update(
				{
					"abbr": abbr,
					"amount": amount,
					"default_amount": amount,
					"additional_amount": 0,
					"depends_on_payment_days": 0,
					"do_not_include_in_total": 0,
					"statistical_component": 0,
					"variable_based_on_taxable_salary": 0,
					"is_flexible_benefit": 0,
					"amount_based_on_formula": 0,
					"formula": None,
					"condition": None,
				}
			)

	def _refuse_changed_amounts(self, result):
		"""Submitting must not change what was checked and approved as a draft."""
		for side, table in TABLES.items():
			approved = {row.salary_component: row.amount for row in self.get(table)}
			if approved != result.by_item(side):
				frappe.throw(
					_(
						"The amounts of {0} changed after the salary slip was calculated. Save it and check it again."
					).format(self.employee_name),
					title=_("Salary Slip Is Outdated"),
				)

	def create_benefits_ledger_entry(self):
		"""HRMS calls this on submit and reads values that only its own calculation sets. Its benefits are not used here."""
		if not is_enabled(self.company):
			return super().create_benefits_ledger_entry()

	def get_year_to_date_period(self):
		if not is_enabled(self.company):
			return super().get_year_to_date_period()
		return PayrollMonth.of(self.start_date).tax_year

	def compute_month_to_date(self):
		if not is_enabled(self.company):
			return super().compute_month_to_date()
		# one slip per person and Jalali month
		self.month_to_date = self.net_pay


def keep_record(doc, method=None):
	"""What the slip was calculated from, and how."""
	if is_enabled(doc.company):
		store.keep(doc.flags.calculation, {"salary_slip": doc.name})


def activate_record(doc, method=None):
	if is_enabled(doc.company):
		store.activate(doc.name)
		plans.refresh_status(doc.employee)


def tell_form(doc, method=None):
	"""For the forms of Salary Slip and Payroll Entry: the month they belong to, instead of the HRMS buttons."""
	if is_enabled(doc.company) and doc.start_date and (month := locks.month_on(doc.company, doc.start_date)):
		doc.set_onload("payroll_month", month.name)


def supersede_record(doc, method=None):
	if is_enabled(doc.company):
		store.supersede(doc.name)
		plans.refresh_status(doc.employee)
