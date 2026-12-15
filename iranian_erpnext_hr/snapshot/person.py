"""One person's month from the personnel documents: which days they are employed, on which terms, and with which family."""

from dataclasses import dataclass
from datetime import timedelta
from fractions import Fraction

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.localization.calendar import format_jalali, to_jalali

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.segments import cut
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import FEES, HOURLY, LABOUR_SUPPLY, NO_TERMS, periods, terms
from iranian_erpnext_hr.snapshot import versions

INSURANCE_STATUS = {
	"Insured": m.INSURED,
	"Other Fund": m.OTHER_FUND,
	"Retired": m.RETIRED,
	"Exempt": m.INSURANCE_EXEMPT,
}
TAX_STATUS = {"Main Employer": m.MAIN_EMPLOYER, "Other Employer": m.OTHER_EMPLOYER, "Exempt": m.EXEMPT_PERSON}
UNITS = {"Per Day": m.PER_DAY, "Per Month": m.PER_MONTH}


@dataclass(frozen=True)
class Terms:
	"""What applies on one day. Days with equal terms are one part of the month."""

	order: str
	site: str
	workshop: str
	contract: str
	share: Fraction
	wage: int
	seniority: int
	items: tuple[m.OrderItem, ...]
	married: bool
	children: int
	insurance_status: str
	wage_parameters: str
	insurance_parameters: str
	allowances_exempt: bool = False

	def segment(self, first_day, last_day, work):
		return m.Segment(
			first_day=first_day,
			last_day=last_day,
			wage_parameters=self.wage_parameters,
			insurance_parameters=self.insurance_parameters,
			work=work,
			contract=self.contract,
			wage=self.wage,
			seniority=self.seniority,
			items=self.items,
			married=self.married,
			children=self.children,
			insurance_status=self.insurance_status,
			contracted_share=self.share,
		)


@dataclass(frozen=True)
class Part:
	first: object
	last: object
	terms: Terms


class PersonMonth:
	"""``draft`` is an order that is not submitted yet; it then applies from its own date, as if it were."""

	def __init__(self, employee, month, draft=None):
		self.employee, self.month = frappe.get_doc("Employee", employee), month
		self.company = self.employee.company
		self.draft = draft
		self.notes = []
		self.contracts = terms.contracts_of(employee)
		self.orders = terms.orders_of(employee, month.end)
		if draft:
			self.orders = [row for row in self.orders if row.effective_from <= getdate(draft.effective_from)]
			self.orders.append(
				frappe._dict(
					name=draft.name,
					kind=draft.kind,
					effective_from=getdate(draft.effective_from),
					contract=draft.contract,
				)
			)
		self._documents = {draft.name: draft} if draft else {}
		self.policy = versions.policy(
			frappe.get_cached_doc(versions.POLICY, versions.policy_of(self.company, month))
		)
		self.wage_sets = versions.parameter_timeline(versions.WAGE, month.start, month.end)
		self.insurance_sets = versions.parameter_timeline(versions.INSURANCE, month.start, month.end)

	def parts(self):
		"""The days on which the person is employed, cut wherever something changes."""
		first, last = self.month.start, self.month.end
		days = {first}
		days.update(getdate(row.effective_from) for row in self.orders)
		days.update(periods.change_days(self.contracts, end="until"))
		for field in ("ir_dependants", "ir_insurance_periods", "ir_hard_job_periods"):
			days.update(periods.change_days(self.employee.get(field) or []))
		days.update(day for day, _name in (*self.wage_sets, *self.insurance_sets))
		if self.policy.allowances_exempt_from:
			days.update(
				day
				for day in (first + timedelta(days=offset) for offset in range(self.month.days))
				if versions.jalali_date(day) == self.policy.allowances_exempt_from
			)
		timeline = [(day, self.terms_on(day)) for day in sorted(days) if first <= day <= last]
		return [
			Part(start, end, values["terms"])
			for start, end, values in cut(first, last, {"terms": timeline})
			if values["terms"]
		]

	def terms_on(self, day):
		rows = [row for row in self.orders if getdate(row.effective_from) <= day]
		if not rows or rows[-1].kind in NO_TERMS:
			return None  # not employed, or suspended: no pay and no insured days
		order = self.document(rows[-1].name)
		signed = frappe.get_cached_doc(terms.CONTRACT, order.contract)
		contract = periods.row_on([frappe._dict(row, to_date=row.until) for row in self.contracts], day)
		if not contract:
			self.note(_("There is no valid contract on {0}.").format(format_jalali(day)))
			contract = signed
		if contract.kind == LABOUR_SUPPLY:
			return None
		hard_job = terms.hard_job_on(self.employee, day)
		share = terms.contracted_share(contract, hard_job)
		if (contract.kind, share) != (signed.kind, terms.contracted_share(signed, hard_job)):
			frappe.throw(
				_("The contract {0} has another kind or other hours than {1}. It needs a new order.").format(
					contract.name, signed.name
				)
			)
		family = [row for row in self.employee.get("ir_dependants") or [] if periods.covers(row, day)]
		return Terms(
			order=order.name,
			site=order.site,
			workshop=frappe.get_cached_value("Payroll Site", order.site, "workshop"),
			contract=m.FEE if contract.kind in FEES else m.HOURLY if contract.kind == HOURLY else m.DAILY,
			share=share,
			wage=int(order.wage or 0),
			seniority=int(order.seniority or 0),
			items=tuple(
				m.OrderItem(row.salary_component, UNITS[row.unit], int(row.amount)) for row in order.items
			),
			married=any(row.for_marriage for row in family),
			children=sum(1 for row in family if row.for_child),
			insurance_status=INSURANCE_STATUS[self.status_on("ir_insurance_periods", day)],
			wage_parameters=latest(self.wage_sets, day),
			insurance_parameters=latest(self.insurance_sets, day),
			allowances_exempt=bool(
				self.policy.allowances_exempt_from
				and self.policy.allowances_exempt_from <= versions.jalali_date(day)
			),
		)

	def status_on(self, fieldname, day):
		row = periods.row_on(self.employee.get(fieldname) or [], day)
		if not row:
			frappe.throw(
				_("{0} has no {1} on {2}. Enter it in the employee's personnel file.").format(
					self.employee.employee_name,
					_(self.employee.meta.get_label(fieldname)),
					format_jalali(day),
				)
			)
		return row.status

	def document(self, name):
		if name not in self._documents:
			self._documents[name] = frappe.get_cached_doc(terms.ORDER, name)
		return self._documents[name]

	def note(self, message):
		if message not in self.notes:
			self.notes.append(message)

	def snapshot(self, work=None):
		"""``work(part)`` gives the work rows of a part of the month; without it the person worked on every day."""
		return self.snapshot_of(self.parts(), work or full_attendance)

	def snapshot_of(self, parts, work):
		if not parts:
			frappe.throw(
				_("{0} is not employed in this month.").format(self.employee.employee_name),
				title=_("Payroll Calculation"),
			)
		segments = tuple(
			part.terms.segment(to_jalali(part.first).day, to_jalali(part.last).day, work(part))
			for part in parts
		)
		return m.Snapshot(
			year=self.month.year,
			month=self.month.month,
			days=self.month.days,
			policy=self.policy,
			wage_parameters={
				name: versions.wage_parameters(name)
				for name in {segment.wage_parameters for segment in segments}
			},
			insurance_parameters={
				name: versions.insurance_parameters(name)
				for name in {segment.insurance_parameters for segment in segments}
			},
			tax_parameters=versions.tax_parameters(versions.parameter_set_on(versions.TAX, self.month.start)),
			tax_reliefs=self.tax_reliefs(),
			segments=segments,
			workshops={
				name: m.Workshop(self.relief_of(name))
				for name in {entry.workshop for segment in segments for entry in segment.work}
			},
			tax_status=TAX_STATUS[self.status_on("ir_tax_periods", parts[0].first)],
		)

	def relief_kinds(self, day):
		return {
			row.relief_kind for row in self.employee.get("ir_tax_reliefs") or [] if periods.covers(row, day)
		}

	def tax_reliefs(self):
		"""The salary-tax reliefs of the month (design 15.4, P1). Year to date, the whole year is taxed under this month's
		reliefs, so they must be the same in every month of the tax year the person was employed in."""
		kinds = self.relief_kinds(self.month.start)
		if self.policy.tax_method == m.YEAR_TO_DATE:
			first = max(self.month.tax_year[0], getdate(self.employee.date_of_joining))
			month = PayrollMonth.of(first)
			while month < self.month:
				if self.relief_kinds(month.start) != kinds:
					frappe.throw(
						_(
							"The tax reliefs of {0} change within the tax year ({1}). Year to date, the whole year would be "
							"taxed under the reliefs of this month; how such a year is taxed is not settled (D20)."
						).format(self.employee.employee_name, format_jalali(month.start)),
						title=_("Payroll Calculation"),
					)
				month = month.after(1)
		if not kinds:
			return ()
		return versions.tax_reliefs(versions.parameter_set_on(versions.TAX, self.month.start), kinds)

	def relief_of(self, workshop):
		row = periods.row_on(frappe.get_cached_doc("Insurance Workshop", workshop).reliefs, self.month.start)
		return versions.percent(row.rate) if row else Fraction(0)


def latest(timeline, day):
	return [name for start, name in timeline if start <= day][-1]


def full_attendance(part):
	"""Every day worked, without overtime. The hours of an hourly contract are only known from the monthly work summary."""
	days = (part.last - part.first).days + 1
	insured = {"insured_days": 0} if part.terms.contract == m.HOURLY else {}
	return (m.Work(part.terms.site, part.terms.workshop, days, **insured),)


def whole_month(employee, day, draft=None, month=None):
	"""A whole month under what applies on one day: the order, the family, the statuses and the legal numbers. ``month`` gives it
	another length, so that two days can be compared. ``None`` if the person is not paid by payroll on that day."""
	person = PersonMonth(employee, PayrollMonth.of(day), draft)
	applied = person.terms_on(getdate(day))
	if not applied:
		return None
	person.month = month or person.month
	return person.snapshot_of([Part(person.month.start, person.month.end, applied)], full_attendance)
