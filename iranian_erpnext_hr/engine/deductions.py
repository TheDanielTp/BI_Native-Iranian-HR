"""What is taken from the pay for others, in the order of the design. What does not fit is carried, never lost."""

from dataclasses import dataclass, field
from fractions import Fraction

from iranian_erpnext_hr.engine import law
from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.engine.result import DEDUCTION, EARNING, EMPLOYER, Line
from iranian_erpnext_hr.engine.rounding import to_rial


@dataclass
class Deducted:
	lines: list = field(default_factory=list)
	carried: dict = field(default_factory=dict)
	premiums_complete: bool = True  # every premium that reduces the tax was taken in full


@dataclass(frozen=True)
class Bases:
	fixed: int
	total: int
	insurable: int

	def of(self, name):
		return {m.FIXED_WAGE: self.fixed, m.TOTAL_WAGE: self.total, m.OF_INSURABLE: self.insurable}[name]


def wage_bases(earned):
	wage = [part for part in earned if part.side == EARNING]
	return Bases(
		fixed=sum(part.amount for part in wage if part.pay_item.in_fixed_wage),
		total=sum(part.amount for part in wage if part.pay_item.in_fixed_wage or part.pay_item.in_total_wage),
		insurable=sum(part.insurable for part in earned),
	)


def due(entry, bases):
	amount = entry.amount
	if entry.percent_of:
		amount += to_rial(bases.of(entry.percent_of) * entry.percent)
	return amount if entry.balance is None else min(amount, entry.balance)


def premiums(snapshot, bases):
	return sum(due(entry, bases) for entry in snapshot.deductions if entry.tax_deductible)


def deduct(snapshot, bases, available):
	deducted = Deducted()
	if len({entry.reference for entry in snapshot.deductions}) < len(snapshot.deductions):
		raise CalculationError("A deduction is listed twice.")
	protected = protected_wage(snapshot)
	ordered = sorted(snapshot.deductions, key=lambda entry: m.DEDUCTION_ORDER.index(entry.kind))
	quarter = to_rial(bases.total * law.LIMITED_DEDUCTION, "down")
	for entry in ordered:
		wanted = due(entry, bases)
		possible = max(available, 0)
		if entry.limited:
			possible = max(min(possible - protected, quarter), 0)
		taken = min(wanted, possible)
		if entry.limited:
			quarter -= taken
		available -= taken
		if taken:
			inputs = {"due": wanted, "reference": entry.reference}
			deducted.lines.append(Line(DEDUCTION, entry.item, taken, "deduction", inputs=inputs))
		if taken < wanted:
			deducted.carried[entry.reference] = wanted - taken
			deducted.premiums_complete &= not entry.tax_deductible
		# the employer's share belongs to the month it is due in, also when the employee's part is carried
		employer = entry.employer_amount
		if entry.percent_of:
			employer += to_rial(bases.of(entry.percent_of) * entry.employer_percent)
		if employer:
			if not entry.employer_item:
				raise CalculationError("{0} has an employer share without a pay item.", entry.item)
			inputs = {"due": employer, "reference": entry.reference}
			deducted.lines.append(
				Line(EMPLOYER, entry.employer_item, employer, "employer_share", inputs=inputs)
			)
	return deducted


def protected_wage(snapshot):
	"""The minimum wage of the paid days."""
	total = Fraction(0)
	for segment in snapshot.segments:
		if segment.contract == m.FEE:
			continue
		minimum = snapshot.wage_parameters[segment.wage_parameters].minimum_daily_wage
		total += sum(work.paid_days for work in segment.work) * minimum * segment.contracted_share
	return to_rial(total, "up")
