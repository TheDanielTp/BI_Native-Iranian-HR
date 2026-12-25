"""What the engine is given: one person's month, with every rule and number the calculation uses.

A snapshot is complete. The engine asks nobody anything, so the same snapshot gives the same answer years later. It can be
written to JSON and read back; rates are exact fractions and never floats.
"""

import types
import typing
from dataclasses import dataclass, field, fields, is_dataclass
from fractions import Fraction

# ---- pay items -------------------------------------------------------------------------------------------------------

BASE, SENIORITY = "base", "seniority"
HOUSING, GOODS, MARRIAGE, CHILD = "housing", "goods", "marriage", "child"
OVERTIME, NIGHT, FRIDAY, HOLIDAY, SHIFT = "overtime", "night", "friday", "holiday", "shift"
MISSION = "mission"
GIVEN = "given"  # the amount comes from an order or a batch
EID, SEVERANCE, LEAVE_PAY = "eid", "severance", "leave_pay"  # worked out by a settlement, or given
SETTLEMENT_RULES = (EID, SEVERANCE, LEAVE_PAY)
DIFFERENCE = "difference"  # of an earlier month
INSURANCE_EMPLOYEE, INSURANCE_EMPLOYER = "insurance_employee", "insurance_employer"
INSURANCE_UNEMPLOYMENT, TAX = "insurance_unemployment", "tax"
ROUNDING_BROUGHT, ROUNDING_CARRIED = "rounding_brought", "rounding_carried"

ALLOWANCES = (HOUSING, GOODS, MARRIAGE, CHILD)  # amounts approved by the authorities
PREMIUMS = (OVERTIME, NIGHT, FRIDAY, HOLIDAY, SHIFT)
CALCULATED = (
	DIFFERENCE,
	INSURANCE_EMPLOYEE,
	INSURANCE_EMPLOYER,
	INSURANCE_UNEMPLOYMENT,
	TAX,
	ROUNDING_BROUGHT,
	ROUNDING_CARRIED,
)
RULES = (BASE, SENIORITY, *ALLOWANCES, *PREMIUMS, MISSION, GIVEN, *SETTLEMENT_RULES, *CALCULATED)

# tax treatment of an item
TAXABLE, TAX_EXEMPT, TAX_ALLOWANCE, TAX_EID, TAX_NON_CASH = (
	"taxable",
	"exempt",
	"allowance",
	"eid",
	"non_cash",
)
TAX_TREATMENTS = (TAXABLE, TAX_EXEMPT, TAX_ALLOWANCE, TAX_EID, TAX_NON_CASH)

FOLLOW_POLICY, REDUCE, NEVER_REDUCE = "policy", "reduce", "never"


@dataclass(frozen=True)
class PayItem:
	item: str
	rule: str
	in_fixed_wage: bool = False
	in_total_wage: bool = False
	insurable: bool = False
	tax: str = TAXABLE
	part_month: str = FOLLOW_POLICY


# ---- the company's choices -------------------------------------------------------------------------------------------

FIXED_WAGE, TOTAL_WAGE = "fixed", "total"
BY_MONTH_DAYS, BY_THIRTY, NOT_REDUCED = "month_days", "thirty", "not_reduced"
ALLOWANCES_TAXED, ALLOWANCES_EXEMPT = "taxed", "exempt"
DEDUCT_ALL, DEDUCT_TWO_SEVENTHS, DEDUCT_NOTHING = "all", "two_sevenths", "nothing"
MONTH_ALONE, YEAR_TO_DATE = "month", "year_to_date"
MONTH_IT_BELONGS_TO, MONTH_PAID = "belongs", "paid"
BY_DAYS, BY_PAY = "days", "pay"
FULL_MONTH = "full"
BY_SHARE, IN_FULL = "share", "full"
# design 15.9: single readings that became choices; the defaults are what the engine did before, so older snapshots read
# back the same
EACH_DAY, FULL_MONTH_ONLY = "each_day", "full_month_only"  # R1, an Esfand of 29 days paid as 30
AS_PART_MONTH = (
	"as_part_month"  # R3, the divisor of a monthly item in a daily base: or BY_THIRTY, BY_MONTH_DAYS
)
WAGE_ONLY, WITH_MONTHLY = "wage_only", "with_monthly"  # R4, what missing hours reduce
ALL_BRACKETS, EXEMPTION_ONLY = "all", "exemption"  # R5, what a month of hire or exit scales
EMPLOYED_DAYS, PAID_DAYS = "employed", "paid"  # R5, and by which days
LAST_DAY, REFUSE = "last_day", "refuse"  # R6 an amount given once; R7 and R8 can be refused too
NOT_INSURED = "not_insured"  # R7, insurable pay without an insured day
NET_PLAN = "net_plan"  # R8, an overpaid month


@dataclass(frozen=True)
class Policy:
	"""A choice that is ``None`` was answered "not used". The calculation stops when it needs one."""

	items: tuple[PayItem, ...]
	esfand_days: int  # 29 or 30: what a full Esfand of 29 days is paid for
	part_month: str
	allowances_in_tax: str
	insurance_in_tax: str
	tax_method: str
	part_month_exemption: str  # FULL_MONTH or BY_DAYS
	insurance_rounding: str
	allowances_exempt_from: str | None = None  # Jalali date, 1405-07-01
	premium_base: str | None = None
	shift_base: str | None = None
	hours_in_day: Fraction | None = None
	holiday_premium: Fraction | None = None
	ceiling_shared_by: str | None = None
	difference_insured_in: str | None = None
	difference_taxed_in: str | None = None
	part_time_allowances: dict[str, str] = field(default_factory=dict)  # allowance -> BY_SHARE or IN_FULL
	part_time_insurance_floor: str | None = None  # BY_SHARE or IN_FULL
	esfand_part: str | None = EACH_DAY  # R1
	daily_divisor: str = AS_PART_MONTH  # R3
	shortfall_reduces: str | None = WAGE_ONLY  # R4
	part_month_brackets: str | None = ALL_BRACKETS  # R5
	part_month_days: str | None = EMPLOYED_DAYS  # R5
	given_status: str = LAST_DAY  # R6
	no_insured_days: str = NOT_INSURED  # R7
	overpayment: str = NET_PLAN  # R8
	reduction_other_employer: bool | None = (
		True  # R11: a percentage reduction applies to the other-employer rate too
	)


# ---- what the law fixes ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class WageParameters:
	minimum_daily_wage: int
	housing: int
	goods: int
	marriage: int
	child_days: Fraction  # child allowance in days of the minimum wage


@dataclass(frozen=True)
class InsuranceParameters:
	employee_rate: Fraction
	employer_rate: Fraction
	unemployment_rate: Fraction
	daily_minimum: int
	daily_maximum: int


@dataclass(frozen=True)
class Bracket:
	above: int  # a year
	rate: Fraction


@dataclass(frozen=True)
class TaxParameters:
	brackets: tuple[Bracket, ...]  # the first one starts at the yearly exemption
	eid_part: Fraction  # of the yearly exemption
	non_cash_part: Fraction
	other_employer_rate: Fraction

	@property
	def exemption(self):
		return self.brackets[0].above


# ---- the person's month ----------------------------------------------------------------------------------------------

DAILY, HOURLY, FEE = "daily", "hourly", "fee"
PER_DAY, PER_MONTH = "day", "month"
INSURED, OTHER_FUND, RETIRED, INSURANCE_EXEMPT = "insured", "other_fund", "retired", "exempt"
MAIN_EMPLOYER, OTHER_EMPLOYER, EXEMPT_PERSON = "main", "other", "exempt"
NO_TAX, REDUCED, EXEMPT_UP_TO = "no_tax", "reduced", "exempt_up_to"
MORNING_EVENING, ALL_THREE, WITH_NIGHT = "morning_evening", "all_three", "with_night"


@dataclass(frozen=True)
class OrderItem:
	item: str
	unit: str
	amount: int


@dataclass(frozen=True)
class Work:
	"""What a person did on one site within one segment."""

	site: str
	workshop: str
	days: int  # calendar days, with leave and absence
	unpaid_days: int = 0
	sso_paid_days: int = 0  # sick or maternity leave paid by the SSO
	mission_days: int = 0
	overtime_minutes: int = 0
	night_minutes: int = 0
	friday_minutes: int = 0
	holiday_minutes: int = 0
	shortfall_minutes: int = 0
	shift_days: dict[str, int] = field(default_factory=dict)
	worked_minutes: int = 0  # hourly contracts only
	insured_days: int | None = None  # required for hourly contracts; otherwise the paid days

	@property
	def paid_days(self):
		return self.days - self.unpaid_days - self.sso_paid_days

	@property
	def days_insured(self):
		return self.paid_days if self.insured_days is None else self.insured_days


@dataclass(frozen=True)
class Segment:
	"""Days of the month on which nothing changes."""

	first_day: int
	last_day: int
	wage_parameters: str
	insurance_parameters: str
	work: tuple[Work, ...]
	contract: str = DAILY
	wage: int = 0  # a day, or an hour for an hourly contract
	seniority: int = 0  # a day
	items: tuple[OrderItem, ...] = ()
	married: bool = False
	children: int = 0
	insurance_status: str = INSURED
	contracted_share: Fraction = Fraction(1)

	@property
	def days(self):
		return self.last_day - self.first_day + 1


@dataclass(frozen=True)
class Given:
	"""One amount of this month: a bonus, a correction, or a benefit that was already handed over."""

	item: str
	amount: int
	site: str
	workshop: str
	already_paid: bool = False
	source: str = ""  # the document the amount comes from


@dataclass(frozen=True)
class Difference:
	"""Part of an earlier month that was paid too low or too high. The recalculation of that month supplies all three amounts."""

	year: int
	month: int
	corrects: str
	site: str
	workshop: str
	amount: int
	insurable: int
	taxable: int


@dataclass(frozen=True)
class Contributions:
	"""Insurance already settled for one workshop."""

	insurable: int = 0
	employee: int = 0
	employer: int = 0  # after relief
	unemployment: int = 0


@dataclass(frozen=True)
class EarlierInsurance:
	"""How a workshop insured the person in an earlier month."""

	year: int
	month: int
	workshop: str
	settled: Contributions
	floor: int
	ceiling: int
	parameters: InsuranceParameters
	employer_relief: Fraction = Fraction(0)


@dataclass(frozen=True)
class TaxRelief:
	"""A salary-tax relief of the person in this month, with what the parameters of the period say it does (15.4, P1)."""

	kind: str
	effect: str  # NO_TAX, REDUCED or EXEMPT_UP_TO
	rate: Fraction = Fraction(0)  # REDUCED: the part of the tax that is not withheld
	amount: int = 0  # EXEMPT_UP_TO: a whole month
	combinable: bool = False


@dataclass(frozen=True)
class EarlierTax:
	"""How an earlier month was taxed. ``months`` is how many months the taxable pay covers: 1 for a month alone."""

	year: int
	month: int
	taxable: int
	tax: int
	months: Fraction
	parameters: TaxParameters
	status: str = MAIN_EMPLOYER
	reliefs: tuple[TaxRelief, ...] = ()
	brackets: str = ALL_BRACKETS  # R5, as the policy of that month said
	reduction_other_employer: bool | None = True  # R11, as the policy of that month said


@dataclass(frozen=True)
class SameMonth:
	"""Payments of this month outside the slip, for example a settlement."""

	taxable: int = 0
	tax: int = 0
	insurance: dict[str, Contributions] = field(default_factory=dict)  # by workshop
	months: Fraction | None = None  # of the slip, for a settlement that comes after it


@dataclass(frozen=True)
class YearBefore:
	"""The tax year before this month, with the opening balance."""

	months: Fraction = Fraction(0)
	taxable: int = 0
	tax: int = 0
	eid_exempt: int = 0
	non_cash_exempt: int = 0


COURT, ADVANCE, LOAN, FUND, OTHER = "court", "advance", "loan", "fund", "other"
DEDUCTION_ORDER = (COURT, ADVANCE, LOAN, FUND, OTHER)
OF_INSURABLE = "insurable"


@dataclass(frozen=True)
class Deduction:
	reference: str
	item: str
	kind: str
	amount: int = 0
	percent_of: str | None = None  # FIXED_WAGE, TOTAL_WAGE or OF_INSURABLE
	percent: Fraction = Fraction(0)
	balance: int | None = None  # what is still owed
	limited: bool = (
		False  # Labour Code Art. 44: above the minimum wage only, and at most a quarter of the wage
	)
	tax_deductible: bool = False
	employer_item: str | None = None
	employer_amount: int = 0
	employer_percent: Fraction = Fraction(0)


@dataclass(frozen=True)
class Workshop:
	employer_relief: Fraction = Fraction(0)  # part of the employer's share that is not paid


@dataclass(frozen=True)
class Snapshot:
	year: int
	month: int
	days: int
	policy: Policy
	wage_parameters: dict[str, WageParameters]
	insurance_parameters: dict[str, InsuranceParameters]
	tax_parameters: TaxParameters
	segments: tuple[Segment, ...]
	workshops: dict[str, Workshop]
	tax_status: str = MAIN_EMPLOYER
	tax_reliefs: tuple[TaxRelief, ...] = ()
	given: tuple[Given, ...] = ()
	differences: tuple[Difference, ...] = ()
	earlier_insurance: tuple[EarlierInsurance, ...] = ()
	earlier_tax: tuple[EarlierTax, ...] = ()
	deductions: tuple[Deduction, ...] = ()
	same_month: SameMonth = SameMonth()
	year_before: YearBefore = YearBefore()
	net_multiple: int = 1
	rounding_brought: int = 0

	def to_dict(self):
		return plain(self)

	@classmethod
	def from_dict(cls, data):
		return _read(cls, data, "snapshot")


# ---- JSON ------------------------------------------------------------------------------------------------------------


def plain(value):
	"""A snapshot or a result as JSON can keep it."""
	if is_dataclass(value):
		return {f.name: plain(getattr(value, f.name)) for f in fields(value)}
	if isinstance(value, dict):
		return {key: plain(entry) for key, entry in value.items()}
	if isinstance(value, tuple):
		return [plain(entry) for entry in value]
	return str(value) if isinstance(value, Fraction) else value


def read(kind, data):
	"""Read back one of the classes of the engine."""
	return _read(kind, data, kind.__name__)


def _read(kind, value, where):
	origin, arguments = typing.get_origin(kind), typing.get_args(kind)
	if origin is types.UnionType or origin is typing.Union:
		if value is None:
			return None
		return _read(next(a for a in arguments if a is not type(None)), value, where)
	if origin is tuple:
		return tuple(_read(arguments[0], entry, f"{where}[{i}]") for i, entry in enumerate(value))
	if origin is dict:
		return {key: _read(arguments[1], entry, f"{where}.{key}") for key, entry in value.items()}
	if is_dataclass(kind):
		hints = typing.get_type_hints(kind)
		if unknown := set(value) - set(hints):
			raise ValueError(f"{where}: unknown {', '.join(sorted(unknown))}")
		return kind(**{key: _read(hints[key], entry, f"{where}.{key}") for key, entry in value.items()})
	if kind is tuple:
		return tuple(value)
	if kind is Fraction and type(value) in (int, str):
		return Fraction(value)
	if type(value) is not kind:
		raise TypeError(f"{where}: {value!r} is not {kind.__name__}")
	return value
