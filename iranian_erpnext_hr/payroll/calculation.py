"""One person's whole month: everything the documents say about it, and what the engine makes of it."""

from dataclasses import dataclass, replace

import frappe
from frappe.utils import cint

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.calculate import calculate
from iranian_erpnext_hr.engine.checks import check_snapshot
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.engine.result import Result
from iranian_erpnext_hr.inputs import amounts, plans, work
from iranian_erpnext_hr.payroll import differences
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.records import history
from iranian_erpnext_hr.snapshot import messages, versions
from iranian_erpnext_hr.snapshot.person import PersonMonth

MONTH = "Payroll Month"


@dataclass(frozen=True)
class Calculation:
	employee: str
	payroll_month: str  # the document
	home: str  # the last site of the month
	policy: str
	parameter_sets: tuple[str, ...]
	notes: tuple[str, ...]
	snapshot: m.Snapshot
	result: Result


def jalali(payroll_month):
	return PayrollMonth.of(frappe.get_cached_value(MONTH, payroll_month, "start_date"))


def of_month(employee, payroll_month):
	"""What the salary slip of a month pays."""
	person, snapshot = snapshot_of(employee, payroll_month)
	month, company = person.month, person.company
	history.check_opening(person.employee, company, month)
	earlier = differences.of_month(employee, payroll_month, month)
	snapshot = replace(
		snapshot,
		deductions=(*snapshot.deductions, *plans.deductions_of(person.employee, month)),
		net_multiple=cint(frappe.get_cached_value("Payroll Company Settings", company, "net_multiple")) or 1,
		rounding_brought=history.rounding_brought(employee, month),
		same_month=history.same_month(employee, payroll_month, slips=False),
		**earlier,
	)
	for entry in earlier["differences"]:
		_add_workshop(person, snapshot, entry.workshop)
	return _calculated(person, payroll_month, snapshot)


def again(employee, payroll_month):
	"""What the pay of an earlier month should have been, by what is known today. Deductions for others are not part of it."""
	person, snapshot = snapshot_of(employee, payroll_month, corrected=True)
	return _calculated(person, payroll_month, replace(snapshot, deductions=()))


def snapshot_of(employee, payroll_month, corrected=False):
	month = jalali(payroll_month)
	person = PersonMonth(employee, month)
	parts = person.parts()
	rows = work.rows_of(employee, payroll_month, corrected)
	snapshot = person.snapshot_of(parts, work.WorkOfPerson(person, parts, rows))
	given, deductions = amounts.amounts_of(employee, payroll_month, month, home_of(snapshot))
	for entry in given:
		_add_workshop(person, snapshot, entry.workshop)
	year = history.year_before(employee, month)
	return person, replace(snapshot, given=given, deductions=deductions, year_before=year)


def home_of(snapshot):
	worked = [entry for segment in snapshot.segments for entry in segment.work if entry.days]
	return worked[-1].site if worked else None


def _add_workshop(person, snapshot, workshop):
	"""An amount can belong to a site where the person did not work in this month."""
	snapshot.workshops.setdefault(workshop, m.Workshop(person.relief_of(workshop)))


def _calculated(person, payroll_month, snapshot):
	try:
		result = calculate(snapshot)
	except CalculationError as error:
		messages.throw(error)
	sets = {*snapshot.wage_parameters, *snapshot.insurance_parameters}
	sets.add(versions.parameter_set_on(versions.TAX, person.month.start))
	return Calculation(
		employee=person.employee.name,
		payroll_month=payroll_month,
		home=home_of(snapshot),
		policy=versions.policy_of(person.company, person.month),
		parameter_sets=tuple(sorted(sets)),
		notes=tuple(person.notes),
		snapshot=snapshot,
		result=result,
	)


def check(snapshot):
	"""What the engine would refuse before it calculates anything."""
	try:
		check_snapshot(snapshot)
	except CalculationError as error:
		messages.throw(error)
