import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, fmt_money, getdate

from iranian_erpnext_hr.inputs import plans
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import names, periods
from iranian_erpnext_hr.records import ACTIVE, LINE, RECORD

MONEY = ("amount", "employer_amount", "total", "repaid_before")


class PayrollDeductionPlan(Document):
	"""Something that is taken from the pay of a person every month: savings, a loan, an insurance premium, a court order."""

	@property
	def rules(self):
		return frappe.get_cached_doc(plans.TYPE, self.deduction_type)

	def onload(self):
		if self.docstatus == 1 and self.total:
			self.set_onload("balance", plans.balance_of(self))

	def validate(self):
		self.company = frappe.db.get_value("Employee", self.employee, "company")
		names.check_company(self, "deduction_type")
		self.set_whole_months()
		self.clear_unused()
		self.check_whole_numbers()
		self.set_instalments()
		self.check_amounts()
		self.set_payment()
		self.check_cap()
		if self.docstatus == 0:  # saving a rejected plan asks again
			self.status = plans.REQUESTED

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

	def check_whole_numbers(self):
		for field in MONEY:
			value = self.get(field) or 0
			if value < 0 or value != int(value):
				frappe.throw(_("{0} must be a whole number of rials.").format(_(self.meta.get_label(field))))

	def set_instalments(self):
		"""A number of instalments gives the amount of a month. What rounding leaves over is added to the first or the last
		one, so there is never one instalment more for a few rials."""
		self.instalments, self.remainder = cint(self.instalments), 0
		if not self.instalments:
			self.remainder_in = None
			return
		if self.instalments < 0:
			frappe.throw(_("The number of instalments cannot be below zero."))
		if self.amount_rule != plans.FIXED:
			frappe.throw(_("A number of instalments needs a fixed amount."))
		owed = int(self.total or 0) - int(self.repaid_before or 0)
		if owed <= 0:
			frappe.throw(
				_("Enter the total of the loan. The instalments are worked out from what is still owed.")
			)
		unit = cint(self.rules.instalment_unit) or 1
		self.amount = owed // self.instalments // unit * unit
		if not self.amount:
			frappe.throw(
				_("{0} in {1} instalments, rounded down to {2} rials, leaves nothing for a month.").format(
					fmt_money(owed, 0), self.instalments, fmt_money(unit, 0)
				)
			)
		self.remainder = owed - self.amount * self.instalments
		self.remainder_in = self.remainder_in or self.rules.remainder_in or plans.LAST

	def set_payment(self):
		"""Whether the plan waits for the payment of the loan. A plan keeps what its type said when it was written."""
		self.waits_for_payment = int(
			self.rules.kind == plans.LOAN and bool(self.rules.waits_for_payment) and not self.recalculation
		)
		if not self.waits_for_payment:
			self.paid_on = None
		self.check_paid_on()

	def check_paid_on(self):
		if self.paid_on and getdate(self.paid_on) > getdate():
			frappe.throw(_("The day the loan was paid cannot be in the future."))

	def check_cap(self):
		"""The limit counts everything the person owes with loans of this type, also those that are not paid yet."""
		cap = int(self.rules.highest_loan or 0) if self.rules.kind == plans.LOAN else 0
		if not cap or self.recalculation:
			self.cap_reason = None
			return
		if not self.total:
			frappe.throw(_("{0} has a limit. Enter the total of the loan.").format(self.deduction_type))
		others = plans.owed_with(self.deduction_type, self.employee, leave_out=self.name)
		owed = others + int(self.total) - int(self.repaid_before or 0)
		if owed <= cap:
			self.cap_reason = None
		elif not (self.cap_reason or "").strip():
			frappe.throw(
				_(
					"With this loan {0} would owe {1}, and {2} allows {3}. Lower the loan, or enter the reason for exceeding the limit."
				).format(
					self.employee_name or self.employee,
					fmt_money(owed, 0),
					self.deduction_type,
					fmt_money(cap, 0),
				)
			)

	def check_amounts(self):
		for field in ("percent", "employer_percent"):
			if not 0 <= (self.get(field) or 0) <= 100:
				frappe.throw(_("{0} must be between 0 and 100.").format(_(self.meta.get_label(field))))
		if not (self.amount or self.percent or self.employer_amount or self.employer_percent):
			frappe.throw(_("Enter the amount or the percentage."))
		if plans.PERCENTAGE in (self.amount_rule, self.employer_rule) and not self.percent_of:
			frappe.throw(_("Enter {0}.").format(_(self.meta.get_label("percent_of"))))
		if (self.repaid_before or 0) > (self.total or 0):
			frappe.throw(_("More was repaid than the total."))
		if self.employer_rule != "None" and not self.rules.employer_item:
			frappe.throw(_("{0} has no pay item for an employer share.").format(self.deduction_type))
		if self.docstatus == 0 and self.rules.disabled:
			frappe.throw(_("{0} is disabled.").format(self.deduction_type))

	@frappe.whitelist()
	def reject(self, reason: str) -> None:
		"""The request stays as a draft. Whoever wrote it can change it, and saving it asks again. What is rejected is the
		request as it was saved, also when its type would no longer allow it: that may be why."""
		self.reload()
		self.check_permission("submit")
		if self.docstatus != 0:
			frappe.throw(_("Only a request can be rejected."))
		if not (reason or "").strip():
			frappe.throw(_("Enter the reason for the rejection."))
		self.rejection_reason = reason.strip()
		self.status = plans.REJECTED
		self.flags.ignore_validate = True
		self.save()
		self.flags.ignore_validate = False

	def before_submit(self):
		if self.get_db_value("status") == plans.REJECTED:
			frappe.throw(_("{0} was rejected. Save it again first to ask once more.").format(self.name))
		self.rejection_reason = None
		self.status = plans.status_of(self)

	def on_submit(self):
		self.tell_months()

	def tell_months(self):
		first = plans.first_day(self)
		if first:  # a loan that is not paid yet changes no month
			locks.terms_changed(
				self, self.employee, self.company, first, self.to_date or None, never_back=True
			)

	def before_update_after_submit(self):
		self.set_whole_months()
		if not self.waits_for_payment:
			self.paid_on = None
		self.check_paid_on()
		self.status = plans.status_of(self)

	def on_update_after_submit(self):
		"""The last month, the pauses and the day of payment can still change, but not for a month that is paid."""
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
		self.db_set("status", plans.CANCELLED)
		self.tell_months()


def runs_in(plan, month):
	first = month.start_date
	return (
		getdate(plan.from_date) <= first
		and (not plan.to_date or getdate(plan.to_date) >= first)
		and not cint(any(periods.covers(row, first) for row in plan.pauses))
		and not plans.waits(plan, month.end_date)
	)
