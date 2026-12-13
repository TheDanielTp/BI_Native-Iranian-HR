import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, getdate

from iranian_erpnext_hr.inputs import plans
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import names, periods
from iranian_erpnext_hr.records import ACTIVE, LINE, RECORD

MONEY = ("amount", "employer_amount", "total", "repaid_before")


class PayrollDeductionPlan(Document):
	"""Something that is taken from the pay of a person every month: savings, a loan, an insurance premium, a court order."""

	def onload(self):
		if self.docstatus == 1 and self.total:
			self.set_onload("balance", plans.balance_of(self))

	def validate(self):
		self.company = frappe.db.get_value("Employee", self.employee, "company")
		names.check_company(self, "deduction_type")
		self.set_whole_months()
		self.clear_unused()
		self.check_amounts()

	def set_whole_months(self):
		self.from_date = PayrollMonth.of(self.from_date).start
		if self.to_date:
			self.to_date = PayrollMonth.of(self.to_date).end
		periods.check_order(self, _("Months"))
		for row in self.pauses:
			row.from_date, row.to_date = (
				PayrollMonth.of(row.from_date).start,
				PayrollMonth.of(row.to_date).end,
			)
		periods.check_no_overlap(self.pauses, _("Pauses"))

	def clear_unused(self):
		if self.amount_rule == plans.PERCENTAGE:
			self.amount = 0
		else:
			self.percent = 0
		if self.employer_rule != "Amount":
			self.employer_amount = 0
		if self.employer_rule != plans.PERCENTAGE:
			self.employer_percent = 0
		if plans.PERCENTAGE not in (self.amount_rule, self.employer_rule):
			self.percent_of = None

	def check_amounts(self):
		for field in MONEY:
			value = self.get(field) or 0
			if value < 0 or value != int(value):
				frappe.throw(_("{0} must be a whole number of rials.").format(_(self.meta.get_label(field))))
		for field in ("percent", "employer_percent"):
			if not 0 <= (self.get(field) or 0) <= 100:
				frappe.throw(_("{0} must be between 0 and 100.").format(_(self.meta.get_label(field))))
		if not (self.amount or self.percent or self.employer_amount or self.employer_percent):
			frappe.throw(_("Enter the amount or the percentage."))
		if plans.PERCENTAGE in (self.amount_rule, self.employer_rule) and not self.percent_of:
			frappe.throw(_("Enter {0}.").format(_(self.meta.get_label("percent_of"))))
		if (self.repaid_before or 0) > (self.total or 0):
			frappe.throw(_("More was repaid than the total."))
		kind = frappe.get_cached_doc(plans.TYPE, self.deduction_type)
		if self.employer_rule != "None" and not kind.employer_item:
			frappe.throw(_("{0} has no pay item for an employer share.").format(self.deduction_type))
		if self.docstatus == 0 and kind.disabled:
			frappe.throw(_("{0} is disabled.").format(self.deduction_type))

	def on_submit(self):
		self.tell_months()

	def tell_months(self):
		locks.terms_changed(
			self, self.employee, self.company, self.from_date, self.to_date or None, never_back=True
		)

	def on_update_after_submit(self):
		"""The last month and the pauses can still change, but not for a month that is paid."""
		before = self.get_doc_before_save()
		for month in locks.months_since(self.company, self.from_date):
			if runs_in(before, month) != runs_in(self, month):
				locks.terms_changed(
					self, self.employee, self.company, month.start_date, month.end_date, never_back=True
				)

	def before_cancel(self):
		if frappe.db.sql(
			f"""select 1 from `tab{LINE}` line join `tab{RECORD}` record on record.name = line.parent
			where line.reference = %s and record.status = %s limit 1""",
			(self.name, ACTIVE),
		):
			frappe.throw(_("{0} was deducted already. Enter the last month instead.").format(self.name))

	def on_cancel(self):
		self.tell_months()


def runs_in(plan, month):
	first = month.start_date
	return (
		getdate(plan.from_date) <= first
		and (not plan.to_date or getdate(plan.to_date) >= first)
		and not cint(any(periods.covers(row, first) for row in plan.pauses))
	)
