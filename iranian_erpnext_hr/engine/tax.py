"""Salary tax of one tax month, for all its payments together."""

from dataclasses import dataclass, field
from fractions import Fraction

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.earnings import chosen
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.engine.result import DEDUCTION, EarlierTaxed, Line
from iranian_erpnext_hr.engine.rounding import to_rial


@dataclass
class Tax:
	lines: list = field(default_factory=list)
	taxable: int = 0
	tax: int = 0
	months: Fraction = Fraction(0)
	earlier: list = field(default_factory=list)  # EarlierTaxed


def by_brackets(taxable, parameters, months, brackets=m.ALL_BRACKETS):
	"""Tax of a taxable amount that covers ``months`` of a year. In a part month, all limits are scaled, or only the
	exemption is and the brackets above it keep their monthly width (R5; with each month taxed alone only)."""
	if brackets == m.EXEMPTION_ONLY and months < 1:
		cut = parameters.exemption * (1 - months) / 12
		limits = [bracket.above / 12 - cut for bracket in parameters.brackets]
	else:
		limits = [bracket.above * months / 12 for bracket in parameters.brackets]
	tax = Fraction(0)
	for index, bracket in enumerate(parameters.brackets):
		above = limits[index]
		below = limits[index + 1] if index + 1 < len(limits) else taxable
		tax += max(min(taxable, below) - above, 0) * bracket.rate
	return to_rial(tax)


def relief_exempt(reliefs, months):
	"""What the reliefs leave free of tax in a taxable amount that covers ``months``."""
	return to_rial(
		sum(relief.amount for relief in reliefs if relief.effect == m.EXEMPT_UP_TO) * Fraction(months)
	)


def check_reliefs(reliefs):
	if len(reliefs) > 1 and not all(relief.combinable for relief in reliefs):
		raise CalculationError(
			"The tax reliefs {0} do not apply together. End one of them, or say in the salary tax parameters that "
			"they apply with other reliefs.",
			", ".join(relief.kind for relief in reliefs),
		)
	if sum(1 for relief in reliefs if relief.effect == m.REDUCED) > 1:
		# whether two reductions add up or apply one after the other is not settled (D20)
		raise CalculationError(
			"Two tax reliefs reduce the tax: {0}. How they apply together is not settled.",
			", ".join(relief.kind for relief in reliefs if relief.effect == m.REDUCED),
		)


def tax_of(taxable, status, parameters, months, reliefs=(), brackets=m.ALL_BRACKETS, other_reduced=True):
	"""Design 15.4, P1: an exempt amount comes off the taxable pay; no tax, or a reduction, applies to the tax. Whether a
	reduction applies to the other-employer rate is the policy's choice (R11)."""
	check_reliefs(reliefs)
	taxable = max(taxable - relief_exempt(reliefs, months), 0)
	if status == m.EXEMPT_PERSON or any(relief.effect == m.NO_TAX for relief in reliefs):
		return 0
	if status == m.OTHER_EMPLOYER:
		tax = to_rial(taxable * parameters.other_employer_rate)
		if any(relief.effect == m.REDUCED for relief in reliefs) and other_reduced is None:
			raise CalculationError(
				"The policy says a tax reduction on the other-employer rate is not used, but {0} has one.",
				", ".join(relief.kind for relief in reliefs if relief.effect == m.REDUCED),
			)
		if not other_reduced:
			return tax
	else:
		tax = by_brackets(taxable, parameters, Fraction(months), brackets)
	for relief in reliefs:
		if relief.effect == m.REDUCED:
			tax = to_rial(tax * (1 - relief.rate))
	return tax


def insurance_part(policy, employee):
	"""How much of the employee's insurance reduces the taxable pay."""
	parts = {m.DEDUCT_ALL: Fraction(1), m.DEDUCT_TWO_SEVENTHS: Fraction(2, 7), m.DEDUCT_NOTHING: Fraction(0)}
	return to_rial(employee * parts[policy.insurance_in_tax])


def tax_month(snapshot, items, earned, insurance, premiums):
	"""``premiums`` are the deducted insurance premiums that Art. 137 takes out of the taxable pay."""
	tax = Tax()
	policy, parameters = snapshot.policy, snapshot.tax_parameters
	gross = sum(part.taxable for part in earned)
	earlier = {}  # month -> taxable difference that is taxed there
	employee = insurance.employee
	for difference in snapshot.differences:
		month = (difference.year, difference.month)
		if _taxed_here(snapshot, month):
			gross += difference.taxable
		else:
			earlier[month] = earlier.get(month, 0) + difference.taxable
	for month, amount in insurance.employee_by_month.items():
		# the insurance of a difference reduces the pay of the month in which the difference is taxed
		if month in earlier:
			earlier[month] -= insurance_part(policy, amount)
		else:
			employee += amount
	if gross < 0:
		raise CalculationError(
			"The taxable pay would be negative. An overpayment is recovered with a deduction."
		)

	tax.taxable = max(gross - insurance_part(policy, employee) - premiums, 0)
	tax.months = _months(snapshot)
	before = snapshot.same_month
	taxable, withheld, months = tax.taxable + before.taxable, before.tax, tax.months
	if policy.tax_method == m.YEAR_TO_DATE and snapshot.tax_status == m.MAIN_EMPLOYER:
		year = snapshot.year_before
		if year.months > snapshot.month - 1:
			raise CalculationError("The tax year has {0} months before this one.", year.months)
		taxable, withheld, months = taxable + year.taxable, withheld + year.tax, months + year.months
	whole = tax_of(
		taxable,
		snapshot.tax_status,
		parameters,
		months,
		snapshot.tax_reliefs,
		policy.part_month_brackets or m.ALL_BRACKETS,
		policy.reduction_other_employer,
	)
	# a year to date can be below what was withheld: it stays in the year and is never paid back here
	tax.tax = max(whole - withheld, 0)
	_add_line(items, tax, tax.tax, None, taxable, months, withheld, snapshot.tax_reliefs)

	then = {(entry.year, entry.month): entry for entry in snapshot.earlier_tax}
	for month, amount in earlier.items():
		if month not in then:
			raise CalculationError("It is not known how {0}/{1} was taxed.", *month)
		if amount < 0:
			raise CalculationError(
				"The taxable pay would be negative. An overpayment is recovered with a deduction."
			)
		entry = then[month]
		taxable = entry.taxable + amount
		whole = tax_of(
			taxable,
			entry.status,
			entry.parameters,
			entry.months,
			entry.reliefs,
			entry.brackets,
			entry.reduction_other_employer,
		)
		due = max(whole - entry.tax, 0)
		tax.earlier.append(EarlierTaxed(*month, amount, due))
		_add_line(items, tax, due, month, taxable, entry.months, entry.tax, entry.reliefs)
	return tax


def _add_line(items, tax, amount, month, taxable, months, withheld, reliefs=()):
	if amount:
		inputs = {"taxable": taxable, "months": months, "withheld": withheld}
		if reliefs:
			inputs["reliefs"] = ", ".join(relief.kind for relief in reliefs)
			inputs["relief_exempt"] = relief_exempt(reliefs, months)
		tax.lines.append(
			Line(DEDUCTION, items.of_rule(m.TAX).item, amount, m.TAX, month=month, inputs=inputs)
		)


def _taxed_here(snapshot, month):
	"""Year to date, a difference of the same tax year makes no separate month: the year is taxed as a whole."""
	if chosen(snapshot.policy, "difference_taxed_in") == m.MONTH_PAID:
		return True
	return snapshot.policy.tax_method == m.YEAR_TO_DATE and month[0] == snapshot.year


def _months(snapshot):
	if not snapshot.segments and snapshot.same_month.months is not None:
		return snapshot.same_month.months  # a settlement after the slip of its month
	employed = sum(segment.days for segment in snapshot.segments)
	if snapshot.policy.part_month_exemption == m.BY_DAYS and 0 < employed < snapshot.days:
		chosen(snapshot.policy, "part_month_brackets")
		if chosen(snapshot.policy, "part_month_days") == m.PAID_DAYS:
			paid = sum(work.paid_days for segment in snapshot.segments for work in segment.work)
			if not paid:
				raise CalculationError(
					"The tax brackets are scaled by paid days, and the month has none. Pay this in another month."
				)
			return Fraction(min(paid, snapshot.days), snapshot.days)
		return Fraction(employed, snapshot.days)
	return Fraction(1)


def classify(snapshot, earned):
	"""Set how much of each part is taxable. Returns what the yearly limits leave free: treatment -> amount."""
	parameters, year = snapshot.tax_parameters, snapshot.year_before
	left = {
		m.TAX_EID: max(to_rial(parameters.exemption * parameters.eid_part) - year.eid_exempt, 0),
		m.TAX_NON_CASH: max(
			to_rial(parameters.exemption * parameters.non_cash_part) - year.non_cash_exempt, 0
		),
	}
	exempt = dict.fromkeys(left, 0)
	for part in earned:
		treatment, free = part.pay_item.tax, 0
		if treatment == m.TAX_EXEMPT:
			free = part.amount
		elif treatment == m.TAX_ALLOWANCE and part.allowance_exempt:
			free = min(part.amount, part.approved_amount)
		elif treatment in left:
			free = min(part.amount, left[treatment] - exempt[treatment])
			exempt[treatment] += free
		part.taxable = part.amount - free
	return exempt
