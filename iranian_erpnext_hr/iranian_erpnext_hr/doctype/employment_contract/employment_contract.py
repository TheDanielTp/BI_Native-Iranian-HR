from datetime import timedelta

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate
from rahparvaz.localization.calendar import format_jalali

from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.month import months_later
from iranian_erpnext_hr.personnel import (
	FULL_TIME,
	FULL_WEEK,
	HARD_JOB_WEEK,
	HOURLY,
	PART_TIME,
	headcount,
	hiring,
	names,
	periods,
	terms,
)


class EmploymentContract(Document):
	def before_validate(self):
		self.site = self.site or default_site(self.employee)
		if self.is_new() and not self.job_requisition and not self.renews:
			self.job_requisition = hiring.requisition_of(self.employee)

	def validate(self):
		self.company = frappe.db.get_value("Employee", self.employee, "company")
		names.check_company(self, "site", "department")
		if self.term == "Permanent":
			self.to_date = None
		elif self.term == "Fixed Term" and not self.to_date:
			frappe.throw(_("A fixed-term contract needs an end date."))
		periods.check_order(self, _("Contract"))
		self.validate_person()
		self.validate_site()
		self.validate_hours()
		self.validate_probation()
		self.validate_renewal()
		hiring.check_contract(self)

	def validate_person(self):
		joined = frappe.db.get_value("Employee", self.employee, "date_of_joining")
		if getdate(self.from_date) < getdate(joined):
			frappe.throw(
				_("The contract starts before {0}, the date of joining.").format(format_jalali(joined))
			)

	def validate_site(self):
		site = frappe.get_cached_doc("Payroll Site", self.site)
		if not site.is_open(getdate(self.from_date)):
			frappe.throw(_("{0} is closed on {1}.").format(self.site, format_jalali(self.from_date)))
		self.staff_category = self.staff_category or site.staff_category

	def validate_hours(self):
		hard_job = terms.hard_job_on(frappe.get_doc("Employee", self.employee), getdate(self.from_date))
		full = HARD_JOB_WEEK if hard_job else FULL_WEEK
		hours = self.weekly_hours or 0
		if self.kind == PART_TIME and not 0 < hours < full:
			frappe.throw(_("A part-time contract needs weekly hours below {0}.").format(full))
		if hours < 0 or (self.kind in (FULL_TIME, HOURLY) and hours > full):
			frappe.throw(_("A week has at most {0} hours.").format(full))

	def validate_probation(self):
		"""Labour Code Art. 11: one month, or three for skilled work."""
		if not self.probation_until:
			return
		months = 3 if self.skilled else 1
		last = months_later(self.from_date, months)
		if not getdate(self.from_date) <= getdate(self.probation_until) <= last:
			frappe.throw(_("The probation of this contract can last until {0}.").format(format_jalali(last)))

	def validate_renewal(self):
		if not self.renews:
			return
		earlier = frappe.get_doc(self.doctype, self.renews)
		if earlier.employee != self.employee or earlier.docstatus != 1:
			frappe.throw(_("{0} is not a submitted contract of this employee.").format(self.renews))
		last = min(getdate(earlier.ended_on or terms.NEVER), getdate(earlier.to_date or terms.NEVER))
		if last == terms.NEVER or getdate(self.from_date) != last + timedelta(days=1):
			frappe.throw(
				_(
					"A renewal begins on the day after {0} ends. Leave the field empty for a new employment."
				).format(self.renews)
			)

	def before_submit(self):
		self.refuse_overlap()
		headcount.check(self)

	def refuse_overlap(self):
		first, last = getdate(self.from_date), getdate(self.to_date or terms.NEVER)
		for other in terms.contracts_of(self.employee):
			if other.until >= first and getdate(other.from_date) <= last:
				frappe.throw(
					_("{0} has the contract {1} in the same period.").format(self.employee_name, other.name)
				)

	def on_submit(self):
		terms.sync_employee(self.employee)
		locks.contract_changed(self)
		hiring.fill(self)

	def on_cancel(self):
		locks.contract_changed(self)
		hiring.reopen(self)


@frappe.whitelist()
def make_renewal(source_name: str, target_doc: str | None = None):
	"""A draft that begins on the day after the last one."""
	source = frappe.get_doc("Employment Contract", source_name)
	source.check_permission("read")
	contract = frappe.copy_doc(source)
	contract.update(
		{
			"renews": source.name,
			"from_date": getdate(source.to_date) + timedelta(days=1) if source.to_date else None,
			"to_date": None,
			"contract_number": None,
			"job_requisition": None,
		}
	)
	return contract


@frappe.whitelist()
def default_site(employee: str) -> str | None:
	frappe.has_permission("Employment Contract", "create", throw=True)
	company = frappe.db.get_value("Employee", employee, "company")
	return frappe.db.get_value("Payroll Company Settings", company, "default_site")
