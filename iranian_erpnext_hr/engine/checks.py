"""What must be true before anything is calculated."""

from itertools import pairwise

from iranian_erpnext_hr.engine import law
from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.engine.rounding import DOWN, NEAREST, UP

CHOICES = {
	"part_month": (m.BY_MONTH_DAYS, m.BY_THIRTY, m.NOT_REDUCED),
	"allowances_in_tax": (m.ALLOWANCES_TAXED, m.ALLOWANCES_EXEMPT),
	"insurance_in_tax": (m.DEDUCT_ALL, m.DEDUCT_TWO_SEVENTHS, m.DEDUCT_NOTHING),
	"tax_method": (m.MONTH_ALONE, m.YEAR_TO_DATE),
	"part_month_exemption": (m.FULL_MONTH, m.BY_DAYS),
	"insurance_rounding": (NEAREST, UP, DOWN),
	"premium_base": (m.FIXED_WAGE, m.TOTAL_WAGE, None),
	"shift_base": (m.FIXED_WAGE, m.TOTAL_WAGE, None),
	"ceiling_shared_by": (m.BY_DAYS, m.BY_PAY, None),
	"difference_insured_in": (m.MONTH_IT_BELONGS_TO, m.MONTH_PAID, None),
	"difference_taxed_in": (m.MONTH_IT_BELONGS_TO, m.MONTH_PAID, None),
	"part_time_insurance_floor": (m.BY_SHARE, m.IN_FULL, None),
	# design 15.9
	"esfand_part": (m.EACH_DAY, m.FULL_MONTH_ONLY, None),
	"daily_divisor": (m.AS_PART_MONTH, m.BY_THIRTY, m.BY_MONTH_DAYS),
	"shortfall_reduces": (m.WAGE_ONLY, m.WITH_MONTHLY, None),
	"part_month_brackets": (m.ALL_BRACKETS, m.EXEMPTION_ONLY, None),
	"part_month_days": (m.EMPLOYED_DAYS, m.PAID_DAYS, None),
	"given_status": (m.LAST_DAY, m.REFUSE),
	"no_insured_days": (m.NOT_INSURED, m.REFUSE),
	"overpayment": (m.NET_PLAN, m.REFUSE),
	"reduction_other_employer": (True, False, None),
}
SEGMENT_CHOICES = {
	"contract": (m.DAILY, m.HOURLY, m.FEE),
	"insurance_status": (m.INSURED, m.OTHER_FUND, m.RETIRED, m.INSURANCE_EXEMPT),
}


def check_choice(name, value, allowed):
	if value not in allowed:
		raise CalculationError("{0} has an unknown value: {1}.", name, value)


def check_policy(policy):
	for name, allowed in CHOICES.items():
		check_choice(name, getattr(policy, name), allowed)
	for rule, choice in policy.part_time_allowances.items():
		check_choice("part_time_allowances", rule, m.ALLOWANCES)
		check_choice("part_time_allowances", choice, (m.BY_SHARE, m.IN_FULL))
	if policy.hours_in_day is not None and not 0 < policy.hours_in_day <= 24:
		raise CalculationError("A day cannot have {0} hours of work.", policy.hours_in_day)
	rules, names = set(), set()
	for entry in policy.items:
		check_choice(entry.item, entry.rule, m.RULES)
		if entry.item in names:
			raise CalculationError("{0} is in the policy twice.", entry.item)
		if entry.rule != m.GIVEN and entry.rule in rules:
			raise CalculationError("Two pay items of the policy have the same rule: {0}.", entry.rule)
		if entry.rule in (*m.PREMIUMS, m.MISSION, *m.CALCULATED) and (
			entry.in_fixed_wage or entry.in_total_wage
		):
			raise CalculationError(
				"{0} cannot be part of the fixed or total wage: it is worked out from them.", entry.item
			)
		check_choice(entry.item, entry.tax, m.TAX_TREATMENTS)
		check_choice(entry.item, entry.part_month, (m.FOLLOW_POLICY, m.REDUCE, m.NEVER_REDUCE))
		if entry.tax == m.TAX_ALLOWANCE and entry.rule not in m.ALLOWANCES:
			raise CalculationError(
				"{0} has no approved amount, so it cannot be tax exempt up to one.", entry.item
			)
		rules.add(entry.rule)
		names.add(entry.item)
	if (policy.allowances_in_tax == m.ALLOWANCES_EXEMPT) != bool(policy.allowances_exempt_from):
		raise CalculationError(
			"The policy needs the date from which allowances are tax exempt, and only then."
		)
	if policy.esfand_days not in (29, 30):
		raise CalculationError("Esfand is paid for 29 or 30 days, not {0}.", policy.esfand_days)
	if policy.part_month_brackets == m.EXEMPTION_ONLY and policy.tax_method == m.YEAR_TO_DATE:
		raise CalculationError(
			"Scaling only the exemption in a month of hire or exit works with each month taxed alone, not with a year to "
			"date."
		)


def check_snapshot(snapshot):
	check_policy(snapshot.policy)
	if not 29 <= snapshot.days <= 31 or not 1 <= snapshot.month <= 12:
		raise CalculationError("A month has 29 to 31 days, not {0}.", snapshot.days)
	brackets = snapshot.tax_parameters.brackets
	if not brackets or any(a.above >= b.above for a, b in pairwise(brackets)):
		raise CalculationError("The tax brackets are missing or not in order.")
	check_choice("tax_status", snapshot.tax_status, (m.MAIN_EMPLOYER, m.OTHER_EMPLOYER, m.EXEMPT_PERSON))
	if not snapshot.segments:
		raise CalculationError("The person has no day in this month. Use a settlement for people who left.")
	if snapshot.net_multiple < 1 or snapshot.rounding_brought < 0:
		raise CalculationError("The rounding of the payment is not possible.")
	previous = 0
	for segment in snapshot.segments:
		if not previous < segment.first_day <= segment.last_day <= snapshot.days:
			raise CalculationError("The parts of the month overlap or are outside it.")
		previous = segment.last_day
		check_segment(segment)
	for entry in snapshot.deductions:
		check_choice(entry.item, entry.kind, m.DEDUCTION_ORDER)
		check_choice(entry.item, entry.percent_of, (None, m.FIXED_WAGE, m.TOTAL_WAGE, m.OF_INSURABLE))
	for entry in (*snapshot.given, *snapshot.deductions):
		if entry.amount < 0:
			raise CalculationError("The amount of {0} is negative.", entry.item)


def check_segment(segment):
	for name, allowed in SEGMENT_CHOICES.items():
		check_choice(name, getattr(segment, name), allowed)
	if sum(work.days for work in segment.work) != segment.days:
		raise CalculationError(
			"The days on the sites from day {0} to {1} do not add up: {2} instead of {3}.",
			segment.first_day,
			segment.last_day,
			sum(work.days for work in segment.work),
			segment.days,
		)
	if not 0 < segment.contracted_share <= 1:
		raise CalculationError("The contracted share is {0}.", segment.contracted_share)
	for work in segment.work:
		numbers = (
			work.days,
			work.unpaid_days,
			work.sso_paid_days,
			work.paid_days,
			work.mission_days,
			work.days_insured,
			*work.shift_days.values(),
			*(getattr(work, f"{name}_minutes") for name in TIMES),
		)
		if min(numbers) < 0 or work.days_insured > work.days or work.mission_days > work.paid_days:
			raise CalculationError("The days or hours on {0} are not possible.", work.site)
		shift_days = sum(work.shift_days.values())
		if shift_days > work.paid_days or set(work.shift_days) - set(law.SHIFTS):
			raise CalculationError("The shift days on {0} are not possible.", work.site)
		if work.night_minutes and shift_days and shift_days == work.paid_days:
			raise CalculationError(
				"On {0} there is night work and a shift allowance for every day. Only one of them is due.",
				work.site,
			)
		hours_only = work.worked_minutes or segment.contract == m.HOURLY
		if hours_only and (segment.contract != m.HOURLY or work.insured_days is None or shift_days):
			raise CalculationError(
				"An hourly contract needs worked hours and insured days, and has no shift days; others have no worked hours."
			)
		if segment.contract == m.FEE and (
			shift_days or any(getattr(work, f"{name}_minutes") for name in TIMES)
		):
			raise CalculationError("A fee is paid without hours, overtime or shifts.")


TIMES = ("overtime", "night", "friday", "holiday", "shortfall", "worked")
