"""What the deduction plans take from a month, with what did not fit into the pay before."""

from fractions import Fraction

import frappe
from frappe.utils import getdate

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.personnel import periods
from iranian_erpnext_hr.records import history
from iranian_erpnext_hr.snapshot import versions

PLAN, TYPE = "Payroll Deduction Plan", "Payroll Deduction Type"
KINDS = {
	"Court Order": m.COURT,
	"Advance": m.ADVANCE,
	"Loan": m.LOAN,
	"Savings or Insurance": m.FUND,
	"Other": m.OTHER,
}
BASES = {"Fixed Wage": m.FIXED_WAGE, "Total Wage": m.TOTAL_WAGE, "Insurable Pay": m.OF_INSURABLE}
PER_PERSON, PERCENTAGE = "Per Covered Person", "Percentage"
SAME = "Same as the Employee"


def deductions_of(employee, month):
	"""``employee`` is the Employee document."""
	names = frappe.get_all(
		PLAN,
		{"employee": employee.name, "docstatus": 1, "from_date": ("<=", month.start)},
		order_by="from_date, creation",
		pluck="name",
	)
	carried = history.carried(employee.name, month)
	for name in names:
		plan = frappe.get_cached_doc(PLAN, name)
		if paused(plan, month):
			carried.pop(name, None)  # it waits with the plan
			continue
		entry = deduction(plan, month, employee, carried.pop(name, None))
		if entry:
			yield entry
	for reference, line in carried.items():  # single amounts that did not fit
		yield m.Deduction(reference, line.salary_component, m.OTHER, int(line.amount))


def paused(plan, month):
	return any(periods.covers(row, month.start) for row in plan.pauses)


def deduction(plan, month, employee, carried):
	running = not plan.to_date or getdate(plan.to_date) >= month.end
	balance = balance_of(plan, month)
	if balance == 0 or not (running or carried):
		return None
	kind = frappe.get_cached_doc(TYPE, plan.deduction_type)
	people = covered_people(employee, month) if plan.amount_rule == PER_PERSON else 1
	amount = employer_amount = 0
	percent = employer_percent = Fraction(0)
	if running:
		if plan.amount_rule == PERCENTAGE:
			percent = versions.percent(plan.percent)
		else:
			amount = int(plan.amount) * people
		if plan.employer_rule == SAME:
			employer_amount, employer_percent = amount, percent
		elif plan.employer_rule == "Amount":
			employer_amount = int(plan.employer_amount) * people
		elif plan.employer_rule == PERCENTAGE:
			employer_percent = versions.percent(plan.employer_percent)
	return m.Deduction(
		reference=plan.name,
		item=kind.deduction_item,
		kind=KINDS[kind.kind],
		amount=amount + int(carried.amount if carried else 0),
		percent_of=BASES[plan.percent_of] if percent or employer_percent else None,
		percent=percent,
		balance=balance,
		limited=bool(kind.limited),
		tax_deductible=bool(kind.tax_deductible),
		employer_item=kind.employer_item or None,
		employer_amount=employer_amount,
		employer_percent=employer_percent,
	)


def balance_of(plan, before=None):
	"""What is still owed, at the beginning of a month or after all approved ones. ``None`` without a total."""
	if not plan.total:
		return None
	repaid = int(plan.repaid_before or 0) + history.deducted(plan.name, plan.employee, before)
	return max(int(plan.total) - repaid, 0)


def covered_people(employee, month):
	"""The employee, and every family member whose supplementary insurance has a day in the month."""
	return 1 + sum(
		1
		for row in employee.get("ir_dependants") or []
		if row.insured_from
		and getdate(row.insured_from) <= month.end
		and (not row.insured_to or getdate(row.insured_to) >= month.start)
	)
