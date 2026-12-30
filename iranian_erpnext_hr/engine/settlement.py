"""Severance, unused leave and Eid when work ends or a year is settled (design 11.1), and the liability a provision keeps
(11.2). What the Labour Code fixes is in ``law``; what is disputed comes from the policy as ``Terms``, and a question the
policy left unanswered stops the calculation instead of being guessed.
"""

from dataclasses import dataclass
from fractions import Fraction

from iranian_erpnext_hr.engine import law
from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.engine.rounding import to_rial

TERMINATION, YEARLY = "termination", "yearly"
NOT_YEARLY, FINAL, ON_ACCOUNT = "not_yearly", "final", "on_account"
LAPSES, IS_PAID = "lapses", "paid"
MORE, LESS, INSTEAD = "more", "less", "instead"
BY_DAYS, BY_MONTHS = "days", "months"  # service counted as days / 365, or months / 12
EID_KIND, SEVERANCE_KIND, LEAVE_KIND = m.EID, m.SEVERANCE, m.LEAVE_PAY


@dataclass(frozen=True)
class Terms:
	"""The policy's answers. ``None`` is a question the company has not answered, or answered "not used"."""

	severance_base: str | None = None  # FIXED_WAGE or TOTAL_WAGE
	yearly_severance: str | None = None  # NOT_YEARLY, FINAL or ON_ACCOUNT
	service_by: str | None = None  # BY_DAYS or BY_MONTHS
	resignation_days: Fraction | None = None
	death_days: Fraction | None = None
	eid_base: str | None = None
	leave_pay_base: str | None = None
	leave_above_limit: str | None = None  # LAPSES or IS_PAID


@dataclass(frozen=True)
class Case:
	purpose: str  # TERMINATION or YEARLY
	terms: Terms
	fixed_daily: Fraction  # fixed wage of a day on the date
	total_daily: Fraction
	minimum_daily: int  # of the date
	eid_days: int  # of the parameter set
	eid_cap_days: int
	reason: str | None = None  # for a termination, one of law.SEVERANCE_DAYS or RESIGNATION, DEATH
	service_days: int = 0  # counted for severance, without unpaid periods
	service_months: Fraction = Fraction(0)
	severance_paid: int = 0  # on account, for the service counted
	eid_months: Fraction = Fraction(0)  # months of the Eid year worked, each part month by its days
	eid_paid: int = 0  # for the same year
	eid_change: str | None = None  # MORE, LESS or INSTEAD: what the company decided for this person
	eid_change_days: Fraction = Fraction(0)
	leave_days: Fraction = Fraction(0)  # balance on the date


@dataclass(frozen=True)
class Amount:
	rule: str
	amount: int
	inputs: dict


def amounts(case):
	"""[Amount] of a settlement: severance, unused leave, Eid; an amount of nothing is left out."""
	found = [_severance(case), _leave(case), _eid(case)]
	return [entry for entry in found if entry and entry.amount]


def liability(case, kind):
	"""What a person would be owed of one kind if work ended on the date, by contract end. Used by provisions."""
	ended = Case(**{**case.__dict__, "purpose": TERMINATION, "reason": law.CONTRACT_END})
	entry = {SEVERANCE_KIND: _severance, LEAVE_KIND: _leave, EID_KIND: _eid}[kind](ended)
	return entry.amount if entry else 0


def needed(value, name):
	if value is None:
		raise CalculationError("The policy says that this is not used, but it is needed: {0}.", name)
	return value


def daily(case, which, name):
	base = {m.FIXED_WAGE: case.fixed_daily, m.TOTAL_WAGE: case.total_daily}[needed(which, name)]
	if base <= 0:
		raise CalculationError("The daily base for {0} is not known.", name)
	return base


def _severance(case):
	terms = case.terms
	if case.purpose == YEARLY:
		if needed(terms.yearly_severance, "yearly_severance") == NOT_YEARLY:
			return None
		days = law.SEVERANCE_DAYS[law.CONTRACT_END]
	elif case.reason == law.RESIGNATION:
		days = needed(terms.resignation_days, "resignation_days")
	elif case.reason == law.DEATH:
		days = needed(terms.death_days, "death_days")
	elif case.reason in law.SEVERANCE_DAYS:
		days = law.SEVERANCE_DAYS[case.reason]
	else:
		raise CalculationError("The reason why work ended is not known.")
	if needed(terms.service_by, "service_by") == BY_DAYS:
		years = Fraction(case.service_days, 365)
	else:
		years = case.service_months / 12
	base = daily(case, terms.severance_base, "severance_base")
	whole = to_rial(Fraction(days) * base * years)
	if whole < case.severance_paid:
		raise CalculationError(
			"More severance was paid on account ({0}) than is due ({1}).", case.severance_paid, whole
		)
	inputs = {"days": days, "base": base, "years": years, "paid_on_account": case.severance_paid}
	return Amount(m.SEVERANCE, whole - case.severance_paid, inputs)


def _leave(case):
	if case.leave_days < 0:
		raise CalculationError(
			"The leave balance is below zero. What was taken too much is recovered with a deduction."
		)
	days = case.leave_days
	if case.purpose == YEARLY:
		above = max(days - law.LEAVE_CARRIED, 0)
		if not above or needed(case.terms.leave_above_limit, "leave_above_limit") == LAPSES:
			return None
		days = above
	if not days:
		return None
	base = daily(case, case.terms.leave_pay_base, "leave_pay_base")
	return Amount(m.LEAVE_PAY, to_rial(days * base), {"days": days, "base": base})


def _eid(case):
	if not case.eid_months:
		return None
	base = daily(case, case.terms.eid_base, "eid_base")
	year = min(case.eid_days * base, case.eid_cap_days * Fraction(case.minimum_daily))
	days = eid_days(case)
	# a day is worth its share of the full year, also where the cap limits the year
	whole = to_rial(year * days / case.eid_days)
	if whole < case.eid_paid:
		raise CalculationError(
			"More Eid was paid for the year ({0}) than is due ({1}).", case.eid_paid, whole
		)
	inputs = {"base": base, "year": year, "months": case.eid_months, "paid": case.eid_paid}
	if case.eid_change:
		inputs["days"] = days
	return Amount(m.EID, whole - case.eid_paid, inputs)


def eid_days(case):
	"""The Eid days of the months worked, with the change the company decided for this person."""
	days = Fraction(case.eid_days) * case.eid_months / 12
	if case.eid_change == INSTEAD:
		return case.eid_change_days
	if case.eid_change == MORE:
		return days + case.eid_change_days
	if case.eid_change == LESS:
		if case.eid_change_days > days:
			raise CalculationError(
				"The Eid days are lowered by {0}, but the person has only {1}.",
				float(case.eid_change_days),
				round(float(days), 2),
			)
		return days - case.eid_change_days
	return days
