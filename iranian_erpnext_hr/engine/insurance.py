"""Social security: one calculation per workshop, because each workshop has its own list."""

from dataclasses import dataclass, field
from fractions import Fraction

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.earnings import chosen
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.engine.result import DEDUCTION, EMPLOYER, EarlierInsured, Insured, Line
from iranian_erpnext_hr.engine.rounding import split, to_rial

RATES = (
	("employee", m.INSURANCE_EMPLOYEE, DEDUCTION),
	("employer", m.INSURANCE_EMPLOYER, EMPLOYER),
	("unemployment", m.INSURANCE_UNEMPLOYMENT, EMPLOYER),
)


@dataclass
class Insurance:
	lines: list = field(default_factory=list)
	workshops: dict = field(default_factory=dict)
	employee: int = 0  # of this month
	employee_by_month: dict = field(default_factory=dict)  # of earlier months
	earlier: list = field(default_factory=list)  # EarlierInsured
	notes: list = field(default_factory=list)


@dataclass
class _Workshop:
	days: int = 0
	floor: Fraction = Fraction(0)
	ceiling: int = 0
	pay: int = 0
	sites: dict = field(default_factory=dict)  # site -> insurable pay
	site_days: dict = field(default_factory=dict)


def insure(snapshot, items, earned):
	insurance = Insurance()
	workshops, parameters = _workshops(snapshot, earned)
	differences = [entry for entry in snapshot.differences if entry.insurable]
	in_earlier_month = (
		bool(differences) and chosen(snapshot.policy, "difference_insured_in") == m.MONTH_IT_BELONGS_TO
	)
	if not in_earlier_month:
		for entry in differences:
			_add_pay(workshops, entry.workshop, entry.site, entry.insurable)
	if min((workshop.pay for workshop in workshops.values()), default=0) < 0:
		raise CalculationError(
			"The insurable pay would be negative. An overpayment is recovered with a deduction."
		)
	for name, workshop in workshops.items():
		if workshop.pay and not workshop.days:
			if snapshot.policy.no_insured_days == m.REFUSE:
				raise CalculationError(
					"{0} has insurable pay but no insured days. Enter the insured days, as the policy asks.",
					name,
				)
			insurance.notes.append(("{0} has insurable pay but no insured days, so it is not insured.", name))
	if parameters:
		_this_month(snapshot, items, insurance, workshops, parameters)
	if in_earlier_month:
		_earlier_months(snapshot, items, insurance)
	return insurance


def _add_pay(workshops, workshop, site, amount):
	entry = workshops.setdefault(workshop, _Workshop())
	entry.pay += amount
	entry.sites[site] = entry.sites.get(site, 0) + amount


def _workshops(snapshot, earned):
	workshops, used = {}, []
	for segment in snapshot.segments:
		if segment.insurance_status != m.INSURED:
			continue
		parameters = snapshot.insurance_parameters[segment.insurance_parameters]
		used.append(parameters)
		floor_share = Fraction(1)
		if segment.contracted_share != 1:
			if chosen(snapshot.policy, "part_time_insurance_floor") == m.BY_SHARE:
				floor_share = segment.contracted_share
		for work in segment.work:
			entry = workshops.setdefault(work.workshop, _Workshop())
			days = work.days_insured
			entry.days += days
			entry.floor += days * parameters.daily_minimum * floor_share
			entry.ceiling += days * parameters.daily_maximum
			entry.site_days[work.site] = entry.site_days.get(work.site, 0) + days
	for part in earned:
		if part.insurable:
			_add_pay(workshops, part.workshop, part.site, part.insurable)
	for name, settled in snapshot.same_month.insurance.items():
		workshops.setdefault(name, _Workshop()).pay += settled.insurable
	if len({(entry.employee_rate, entry.employer_rate, entry.unemployment_rate) for entry in used}) > 1:
		raise CalculationError(
			"The insurance rates change inside the month. They can only change with a month."
		)
	return workshops, used[0] if used else None


def _this_month(snapshot, items, insurance, workshops, parameters):
	for name, base in _bases(snapshot.policy, workshops, insurance.notes).items():
		workshop = workshops[name]
		settled = snapshot.same_month.insurance.get(name, m.Contributions())
		relief = _workshop(snapshot, name).employer_relief
		due = contributions(base, parameters, snapshot.policy.insurance_rounding, relief)
		# what another payment of the month already settled is not deducted again
		due = {key: amount - getattr(settled, key) for key, amount in due.items()}
		if min(due.values()) < 0:
			raise CalculationError("More insurance was already settled for {0} than is due.", name)
		insurance.workshops[name] = Insured(days=workshop.days, insurable=workshop.pay, base=base, **due)
		insurance.employee += due["employee"]
		_add_lines(items, insurance, name, workshop, due, parameters, {"base": base, "relief": relief})


def _workshop(snapshot, name):
	if name not in snapshot.workshops:
		raise CalculationError("The insurance workshop {0} is unknown.", name)
	return snapshot.workshops[name]


def _bases(policy, workshops, notes):
	"""Workshop -> pay between the floor and the ceiling. A person has one ceiling, also with two workshops."""
	bases = {}
	for name, entry in workshops.items():
		# the floor is for the pay itself: applied after sharing, it would lift a person above the one ceiling
		bases[name] = max(entry.pay, to_rial(entry.floor, "up"))
		if bases[name] > entry.pay:
			notes.append(("The insurable pay of {0} is below the minimum, so the minimum is insured.", name))
	ceiling = sum(entry.ceiling for entry in workshops.values())
	shared_by = m.BY_DAYS
	if len(workshops) > 1 and any(bases[name] > entry.ceiling for name, entry in workshops.items()):
		shared_by = chosen(policy, "ceiling_shared_by")
	if shared_by == m.BY_DAYS:
		bases = {name: min(bases[name], entry.ceiling) for name, entry in workshops.items()}
	elif sum(bases.values()) > ceiling:
		bases = dict(zip(bases, split(ceiling, [Fraction(base) for base in bases.values()]), strict=True))
	for name, entry in workshops.items():
		if bases[name] < entry.pay:
			notes.append(("The insurable pay of {0} is above the ceiling.", name))
	return bases


def contributions(base, parameters, rounding, relief=Fraction(0)):
	due = {key: to_rial(base * getattr(parameters, f"{key}_rate"), rounding) for key, _rule, _side in RATES}
	due["employer"] -= to_rial(due["employer"] * relief)
	return due


def _add_lines(items, insurance, name, workshop, due, parameters, inputs, month=None):
	# a site that got less than nothing would turn the shares around
	sites = {site: pay for site, pay in workshop.sites.items() if pay > 0} or workshop.site_days
	for key, rule, side in RATES:
		if not due[key]:
			continue
		weights = [Fraction(weight) for weight in sites.values()]
		for site, amount in zip(sites, split(due[key], weights), strict=True):
			if amount:
				insurance.lines.append(
					Line(
						side,
						items.of_rule(rule).item,
						amount,
						rule,
						site,
						name,
						month,
						{**inputs, "rate": getattr(parameters, f"{key}_rate"), "of_workshop": due[key]},
					)
				)


def _earlier_months(snapshot, items, insurance):
	"""What the list of an earlier month should have had, less what it had."""
	differences = {}
	for entry in snapshot.differences:
		if entry.insurable:
			workshop = differences.setdefault((entry.year, entry.month, entry.workshop), _Workshop())
			workshop.pay += entry.insurable
			workshop.sites[entry.site] = workshop.sites.get(entry.site, 0) + entry.insurable
	earlier = {(entry.year, entry.month, entry.workshop): entry for entry in snapshot.earlier_insurance}
	for key, workshop in differences.items():
		year, month, name = key
		if key not in earlier:
			raise CalculationError("It is not known how {0} was insured in {1}/{2}.", name, year, month)
		if workshop.pay < 0:
			raise CalculationError(
				"The insurable pay would be negative. An overpayment is recovered with a deduction."
			)
		then = earlier[key]
		base = max(min(then.settled.insurable + workshop.pay, then.ceiling), then.floor)
		due = contributions(base, then.parameters, snapshot.policy.insurance_rounding, then.employer_relief)
		due = {name_: amount - getattr(then.settled, name_) for name_, amount in due.items()}
		if min(due.values()) < 0:
			raise CalculationError("More insurance was already settled for {0} than is due.", name)
		insurance.employee_by_month[year, month] = (
			insurance.employee_by_month.get((year, month), 0) + due["employee"]
		)
		insurance.earlier.append(EarlierInsured(year, month, name, workshop.pay, **due))
		_add_lines(items, insurance, name, workshop, due, then.parameters, {"base": base}, (year, month))


def limits(snapshot):
	"""Workshop -> the floor and the ceiling of the month, for insuring a difference of it later."""
	workshops, _parameters = _workshops(snapshot, [])
	return {name: (to_rial(entry.floor, "up"), entry.ceiling) for name, entry in workshops.items()}
