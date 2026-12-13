"""An earlier month as it was paid, and as it should have been."""

from dataclasses import dataclass, field, replace

import frappe
from frappe import _

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.calculate import calculate
from iranian_erpnext_hr.engine.result import EARNING, INFORMATION
from iranian_erpnext_hr.payroll import calculation, locks
from iranian_erpnext_hr.personnel import terms
from iranian_erpnext_hr.records import ACTIVE, RECORD, store

PAY, RECOVER = "Pay", "Recover"
NOT_OF_THE_MONTH = (m.DIFFERENCE, m.ROUNDING_BROUGHT, m.ROUNDING_CARRIED)


@dataclass
class Item:
	"""One pay item on one site."""

	before: int = 0
	now: int = 0
	amount: int = 0
	insurable: int = 0
	taxable: int = 0


@dataclass
class Comparison:
	calculation: object
	items: dict = field(default_factory=dict)  # (item, site, workshop) -> Item
	treatment: str = PAY
	to_recover: int = 0

	@property
	def amount(self):
		return sum(item.amount for item in self.items.values())


def last_record(employee, payroll_month):
	"""How the month stands today: the last submitted recalculation, or else the salary slip."""
	records = frappe.get_all(
		RECORD,
		{"employee": employee, "payroll_month": payroll_month, "status": ACTIVE},
		["name", "recalculation"],
		order_by="creation desc, name desc",
	)
	again = [row for row in records if row.recalculation]
	return (again or records or [frappe._dict()])[0].name


def compare(employee, payroll_month):
	"""A ``Comparison``, or ``None`` if nothing changes."""
	company = frappe.db.get_value(locks.MONTH, payroll_month, "company")
	record = last_record(employee, payroll_month)
	if employee not in terms.people_of_month(company, calculation.jalali(payroll_month)):
		if not record:
			return None
		frappe.throw(_("The person was paid, but is no longer employed in this month."))
	now = calculation.again(employee, payroll_month)
	snapshot, before = store.read(record) if record else (None, None)
	result = Comparison(now, differences(before, now.result))
	if not result.items:
		if before and insured(snapshot, before) != insured(now.snapshot, now.result):
			frappe.throw(
				_(
					"The pay of the month stays the same, but its insurance would change. Correct it with a supplementary insurance list."
				)
			)
		return None
	result.treatment = treatment_of(result.items)
	if result.treatment == RECOVER:
		result.to_recover = max(net_of(snapshot) - net_of(now.snapshot), 0)
	return result


def differences(before, now):
	items = {}
	for result, sign in ((before, -1), (now, 1)):
		for line in result.lines if result else ():
			if line.side not in (EARNING, INFORMATION) or line.rule in NOT_OF_THE_MONTH:
				continue
			item = items.setdefault((line.item, line.site, line.workshop), Item())
			if line.side == EARNING:  # what was handed over already is not paid again
				item.amount += sign * line.amount
				if sign > 0:
					item.now += line.amount
				else:
					item.before += line.amount
			item.insurable += sign * line.insurable
			item.taxable += sign * line.taxable
	return {key: item for key, item in items.items() if item.amount or item.insurable or item.taxable}


def treatment_of(items):
	"""Everything goes up, or everything goes down. Anything else cannot be settled with a salary slip."""
	workshops = {}
	for (_item, _site, workshop), item in items.items():
		workshops[workshop] = workshops.get(workshop, 0) + item.insurable
	numbers = (
		sum(item.amount for item in items.values()),
		sum(item.taxable for item in items.values()),
		*workshops.values(),
	)
	if min(numbers) >= 0:
		return PAY
	if max(numbers) <= 0 and numbers[0] < 0:
		return RECOVER
	frappe.throw(
		_(
			"The pay, the insurance and the tax of the month do not change in the same direction. Correct the insurance and tax lists of the month instead."
		)
	)


def bare(snapshot):
	"""The month alone: without other months, and without what is deducted for others."""
	return replace(
		snapshot,
		differences=(),
		earlier_insurance=(),
		earlier_tax=(),
		deductions=(),
		net_multiple=1,
		rounding_brought=0,
	)


def net_of(snapshot):
	return calculate(bare(snapshot)).net


def insured(snapshot, result):
	"""What the employee pays for insurance in the month itself."""
	if snapshot.differences:
		result = calculate(bare(snapshot))
	return sum(entry.employee for entry in result.insured.values())
