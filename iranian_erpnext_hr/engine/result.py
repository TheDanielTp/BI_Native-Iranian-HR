"""What a calculation returns: lines with a side, a pay item and a whole-rial amount, and the totals made from them."""

from dataclasses import dataclass, field
from fractions import Fraction

from iranian_erpnext_hr.engine import model as m

EARNING = "earning"
DEDUCTION = "deduction"
EMPLOYER = "employer"
INFORMATION = "information"  # already paid or handed over: insured and taxed, but not paid again
SIDES = (EARNING, DEDUCTION, EMPLOYER, INFORMATION)


@dataclass(frozen=True)
class Line:
	side: str
	item: str
	amount: int
	rule: str = ""
	site: str | None = None
	workshop: str | None = None
	month: tuple[int, int] | None = None  # the earlier month it belongs to
	inputs: dict = field(
		default_factory=dict, compare=False
	)  # what the rule worked with, for the explanation
	insurable: int = 0  # how much of an earning enters the insurable pay, before floor and ceiling
	taxable: int = 0  # how much of it enters the taxable pay, before insurance and premiums

	def __post_init__(self):
		if self.side not in SIDES:
			raise ValueError(f"Unknown side: {self.side}")
		if type(self.amount) is not int:
			raise TypeError(f"{self.item}: an amount is a whole number of rials, not {self.amount!r}")


@dataclass(frozen=True)
class Insured:
	"""One workshop's part of the person's month, for the insurance list. Pay and base are those of the whole month; the
	contributions are what this calculation adds to them."""

	days: int
	insurable: int  # before floor and ceiling
	base: int
	employee: int
	employer: int
	unemployment: int


@dataclass(frozen=True)
class EarlierInsured:
	"""What this calculation adds to the insurance of an earlier month."""

	year: int
	month: int
	workshop: str
	insurable: int
	employee: int
	employer: int
	unemployment: int


@dataclass(frozen=True)
class EarlierTaxed:
	"""What this calculation adds to the tax of an earlier month."""

	year: int
	month: int
	taxable: int
	tax: int


@dataclass(frozen=True)
class Result:
	lines: tuple[Line, ...]
	insured: dict[str, Insured] = field(default_factory=dict)  # by workshop
	insured_earlier: tuple[EarlierInsured, ...] = ()
	taxable: int = 0  # of this calculation, after insurance and premiums
	tax: int = 0  # of this month; the tax of earlier months is in ``taxed_earlier``
	taxed_earlier: tuple[EarlierTaxed, ...] = ()
	tax_months: str = "0"  # how much of a tax month it covers
	eid_exempt: int = 0
	non_cash_exempt: int = 0
	carried: dict[str, int] = field(default_factory=dict)  # deduction -> what did not fit into the pay
	rounding_carried: int = 0
	notes: tuple[tuple, ...] = ()  # (message, values...): nothing is wrong, but somebody should know

	def by_item(self, side):
		"""Pay item -> amount of one side, in the order of the lines. Lines of the same item are added up."""
		totals = {}
		for line in self.lines:
			if line.side == side:
				totals[line.item] = totals.get(line.item, 0) + line.amount
		return totals

	def total(self, side):
		return sum(line.amount for line in self.lines if line.side == side)

	@property
	def net(self):
		return self.total(EARNING) - self.total(DEDUCTION)

	def to_dict(self):
		return m.plain(self)

	@classmethod
	def from_dict(cls, data):
		return m.read(
			cls,
			{
				**data,
				"lines": [{**line, "inputs": _exact(line["inputs"])} for line in data["lines"]],
			},
		)


NAMES = ("reference", "source", "corrects")  # inputs that are no numbers


def _exact(inputs):
	return {
		key: Fraction(value) if isinstance(value, str) and key not in NAMES else value
		for key, value in inputs.items()
	}
