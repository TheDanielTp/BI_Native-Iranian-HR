"""The calculation: ``calculate(snapshot) -> Result``."""

from iranian_erpnext_hr.engine import deductions
from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.checks import check_snapshot
from iranian_erpnext_hr.engine.earnings import Items, earn
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.engine.insurance import insure
from iranian_erpnext_hr.engine.result import DEDUCTION, EARNING, Line, Result
from iranian_erpnext_hr.engine.tax import classify, tax_month

# goes up with every change that can change an amount; stored with every calculation
VERSION = 1


def calculate(snapshot):
	check_snapshot(snapshot)
	items = Items(snapshot.policy)
	earned = earn(snapshot, items)
	insurance = insure(snapshot, items, earned)
	exempt = classify(snapshot, earned)
	lines = [
		Line(
			part.side,
			part.pay_item.item,
			part.amount,
			part.pay_item.rule,
			part.site,
			part.workshop,
			inputs=part.inputs,
			insurable=part.insurable,
			taxable=part.taxable,
		)
		for part in earned
	]
	lines += _differences(snapshot, items)
	if snapshot.rounding_brought:
		lines.append(_rounding(EARNING, items, m.ROUNDING_BROUGHT, snapshot.rounding_brought))

	bases = deductions.wage_bases(earned)
	notes = list(insurance.notes)
	premiums = deductions.premiums(snapshot, bases)
	tax, deducted = _tax_and_deductions(snapshot, items, earned, insurance, bases, premiums, lines)
	if premiums and not deducted.premiums_complete:
		# a premium that was not deducted in full does not reduce the tax
		notes.append(("An insurance premium does not fit into the pay, so it does not reduce the tax.",))
		tax, deducted = _tax_and_deductions(snapshot, items, earned, insurance, bases, 0, lines)
	notes += [
		("{0} does not fit into the pay and is carried: {1}.", *entry) for entry in deducted.carried.items()
	]

	lines += [*insurance.lines, *tax.lines, *deducted.lines]
	net = Result(tuple(lines)).net
	rest = net % snapshot.net_multiple
	if rest:
		lines.append(_rounding(DEDUCTION, items, m.ROUNDING_CARRIED, rest))
	return Result(
		lines=tuple(lines),
		insured=insurance.workshops,
		insured_earlier=tuple(insurance.earlier),
		taxable=tax.taxable,
		tax=tax.tax,
		taxed_earlier=tuple(tax.earlier),
		tax_months=str(tax.months),
		eid_exempt=exempt[m.TAX_EID],
		non_cash_exempt=exempt[m.TAX_NON_CASH],
		carried=deducted.carried,
		rounding_carried=rest,
		notes=tuple(notes),
	)


def settle(snapshot):
	"""A settlement: amounts without days of work (design 11.1). Its taxable part joins the tax base of its month through
	``same_month``. An insurable amount needs the month's insurance, which a settlement does not have yet."""
	items = Items(snapshot.policy)
	earned = earn(snapshot, items)
	for part in earned:
		if part.pay_item.insurable:
			raise CalculationError("{0} is insurable. A settlement cannot insure it yet.", part.pay_item.item)
	exempt = classify(snapshot, earned)
	lines = [
		Line(
			part.side,
			part.pay_item.item,
			part.amount,
			part.pay_item.rule,
			part.site,
			part.workshop,
			inputs=part.inputs,
			taxable=part.taxable,
		)
		for part in earned
	]
	insurance = insure(snapshot, items, [])
	bases = deductions.wage_bases(earned)
	tax, deducted = _tax_and_deductions(snapshot, items, earned, insurance, bases, 0, lines)
	lines += [*tax.lines, *deducted.lines]
	notes = [
		("{0} does not fit into the pay and is carried: {1}.", *entry) for entry in deducted.carried.items()
	]
	return Result(
		lines=tuple(lines),
		taxable=tax.taxable,
		tax=tax.tax,
		tax_months="0",
		eid_exempt=exempt[m.TAX_EID],
		non_cash_exempt=exempt[m.TAX_NON_CASH],
		carried=deducted.carried,
		notes=tuple(notes),
	)


def gross(snapshot):
	"""What the person earns, before insurance, tax and deductions: pay item -> amount."""
	check_snapshot(snapshot)
	amounts = {}
	for part in earn(snapshot, Items(snapshot.policy)):
		if part.side == EARNING:
			amounts[part.pay_item.item] = amounts.get(part.pay_item.item, 0) + part.amount
	return amounts


def _tax_and_deductions(snapshot, items, earned, insurance, bases, premiums, lines):
	tax = tax_month(snapshot, items, earned, insurance, premiums)
	available = Result((*lines, *insurance.lines, *tax.lines)).net
	if available < 0:
		raise CalculationError("The pay is not enough for insurance and tax: {0} is missing.", -available)
	return tax, deductions.deduct(snapshot, bases, available)


def _differences(snapshot, items):
	by_month = {}
	for entry in snapshot.differences:
		if (entry.year, entry.month) >= (snapshot.year, snapshot.month):
			raise CalculationError("{0}/{1} is not an earlier month.", entry.year, entry.month)
		by_month[entry.year, entry.month] = by_month.get((entry.year, entry.month), 0) + entry.amount
	if min(by_month.values(), default=0) < 0:
		raise CalculationError(
			"An earlier month was paid too high. An overpayment is recovered with a deduction."
		)
	return [
		Line(
			EARNING,
			items.of_rule(m.DIFFERENCE).item,
			entry.amount,
			m.DIFFERENCE,
			entry.site,
			entry.workshop,
			(entry.year, entry.month),
			{"corrects": entry.corrects},
			entry.insurable,
			entry.taxable,
		)
		for entry in snapshot.differences
		if entry.amount
	]


def _rounding(side, items, rule, amount):
	return Line(side, items.of_rule(rule).item, amount, rule)
