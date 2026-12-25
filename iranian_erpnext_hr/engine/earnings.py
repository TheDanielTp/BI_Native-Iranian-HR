"""What a person earned: every part of the month and every site on its own, exact until the whole item is rounded."""

from dataclasses import dataclass, field
from fractions import Fraction

from iranian_erpnext_hr.engine import law
from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.engine.result import EARNING, INFORMATION
from iranian_erpnext_hr.engine.rounding import to_rial


@dataclass
class Earned:
	"""One pay item on one site in one part of the month."""

	pay_item: m.PayItem
	site: str
	workshop: str
	exact: Fraction
	inputs: dict
	insured: bool
	approved: Fraction = Fraction(0)  # the part of an allowance that the authorities approved
	allowance_exempt: bool = False
	side: str = EARNING
	amount: int = 0
	approved_amount: int = 0
	taxable: int = 0  # set by ``tax.classify``

	@property
	def insurable(self):
		return self.amount if self.insured and self.pay_item.insurable else 0


@dataclass
class Items:
	"""The pay items of the policy by rule and by name."""

	policy: m.Policy
	by_rule: dict = field(init=False)
	by_name: dict = field(init=False)

	def __post_init__(self):
		self.by_rule = {entry.rule: entry for entry in self.policy.items if entry.rule != m.GIVEN}
		self.by_name = {entry.item: entry for entry in self.policy.items}

	def of_rule(self, rule):
		if rule not in self.by_rule:
			raise CalculationError("The policy has no pay item for the rule {0}.", rule)
		return self.by_rule[rule]

	def named(self, name):
		if name not in self.by_name:
			raise CalculationError("The policy does not say how {0} is treated.", name)
		return self.by_name[name]


def chosen(policy, name):
	"""A choice of the policy that this person needs."""
	value = getattr(policy, name)
	if value is None:
		raise CalculationError("The policy says that this is not used, but it is needed: {0}.", name)
	return value


def earn(snapshot, items):
	parts = []
	for segment in snapshot.segments:
		parts += SegmentPay(snapshot, items, segment).parts()
	last = bool(snapshot.segments) and snapshot.segments[-1].insurance_status == m.INSURED
	changes = len({segment.insurance_status for segment in snapshot.segments}) > 1
	if snapshot.given and changes and snapshot.policy.given_status == m.REFUSE:
		raise CalculationError(
			"The insurance status changes inside the month, and the policy does not say which one an amount given once "
			"follows. Pay it in another month or settle it by hand."
		)
	for given in snapshot.given:
		pay_item = items.named(given.item)
		if pay_item.rule not in (m.GIVEN, *m.SETTLEMENT_RULES):
			raise CalculationError("The amount of {0} is calculated, not given.", given.item)
		parts.append(
			Earned(
				pay_item,
				given.site,
				given.workshop,
				Fraction(given.amount),
				{"source": given.source} if given.source else {},
				# an amount without days follows the status on the person's last day
				insured=last,
				side=INFORMATION if given.already_paid else EARNING,
			)
		)
	return round_items(parts)


def round_items(parts):
	"""Each item is rounded once. Its parts take the rounded amount, and the last one takes the rest."""
	groups = {}
	for part in parts:
		if part.exact:
			groups.setdefault((part.side, part.pay_item.item), []).append(part)
	rounded = []
	for group in groups.values():
		for part, amount in zip(group, split_exact([part.exact for part in group]), strict=True):
			part.amount = amount
		if any(part.approved for part in group):
			for part, amount in zip(group, split_exact([part.approved for part in group]), strict=True):
				part.approved_amount = amount
		rounded += group
	return rounded


def split_exact(amounts):
	parts = [to_rial(amount) for amount in amounts]
	last = max(index for index, amount in enumerate(amounts) if amount)
	parts[last] += to_rial(sum(amounts)) - sum(parts)
	return parts


class SegmentPay:
	def __init__(self, snapshot, items, segment):
		self.snapshot, self.items, self.segment = snapshot, items, segment
		self.policy = snapshot.policy
		self.wage_parameters = snapshot.wage_parameters[segment.wage_parameters]
		self.paid_days_of_month = sum(work.paid_days for entry in snapshot.segments for work in entry.work)
		self.orders = self._order_items()
		self.allowances = {} if segment.contract == m.FEE else self._allowances()
		if segment.contract != m.FEE:
			self._check_minimum()

	def parts(self):
		for work in self.segment.work:
			yield from self._wage(work)
			yield from self._order_pay(work)
			yield from self._allowance_pay(work)
			yield from self._mission(work)
			yield from self._premiums(work)

	def earned(self, pay_item, work, exact, inputs, **values):
		insured = self.segment.insurance_status == m.INSURED
		return Earned(pay_item, work.site, work.workshop, Fraction(exact), inputs, insured, **values)

	# ---- terms of the order

	def _order_items(self):
		orders = {}
		for entry in self.segment.items:
			pay_item = self.items.named(entry.item)
			if entry.item in orders:
				raise CalculationError("{0} is in the order twice.", entry.item)
			allowed = {m.GIVEN: (m.PER_DAY, m.PER_MONTH), m.MISSION: (m.PER_DAY,)}
			allowed.update(dict.fromkeys(m.ALLOWANCES, (m.PER_MONTH,)))
			if entry.unit not in allowed.get(pay_item.rule, ()):
				raise CalculationError(
					"{0} cannot be in an order as an amount per {1}.", entry.item, entry.unit
				)
			orders[entry.item] = (pay_item, entry)
		return orders

	def _check_minimum(self):
		"""A wage below the minimum is an error in the order. It is never topped up."""
		minimum = Fraction(self.wage_parameters.minimum_daily_wage)
		if self.segment.contract == m.HOURLY:
			minimum /= self.hours_in_day
		else:
			minimum *= self.segment.contracted_share
		if self.segment.wage < minimum:
			raise CalculationError(
				"The wage in the order is {0}, below the minimum of {1}.",
				self.segment.wage,
				to_rial(minimum, "up"),
			)

	def _allowances(self):
		"""Rule -> (pay item, monthly amount, approved monthly amount). An order may give a higher rate than the approved one; who
		gets an allowance is decided by the registered family, not by the order."""
		values, segment = self.wage_parameters, self.segment
		approved = {m.HOUSING: values.housing, m.GOODS: values.goods}
		if segment.married:
			approved[m.MARRIAGE] = values.marriage
		if segment.children:
			approved[m.CHILD] = segment.children * values.child_days * values.minimum_daily_wage
		given = {
			pay_item.rule: entry.amount * (segment.children if pay_item.rule == m.CHILD else 1)
			for pay_item, entry in self.orders.values()
			if pay_item.rule in m.ALLOWANCES
		}
		allowances = {}
		for rule, amount in approved.items():
			pay_item = self.items.of_rule(rule)
			paid = given.get(rule, amount)
			if paid < amount:
				raise CalculationError("{0} in the order is below the approved amount.", pay_item.item)
			share = self._allowance_share(rule)
			allowances[rule] = (pay_item, Fraction(paid) * share, Fraction(amount) * share)
		return allowances

	def _allowance_share(self, rule):
		if self.segment.contracted_share == 1:
			return Fraction(1)
		choice = self.policy.part_time_allowances.get(rule)
		if choice is None:
			raise CalculationError(
				"The policy does not say how part-time staff get this allowance: {0}.", rule
			)
		return self.segment.contracted_share if choice == m.BY_SHARE else Fraction(1)

	# ---- quantities

	@property
	def hours_in_day(self):
		return chosen(self.policy, "hours_in_day")

	@property
	def esfand(self):
		"""An Esfand of 29 days that is paid like 30: each paid day counts for 30/29, or only a whole month does (R1)."""
		if self.snapshot.month == 12 and self.snapshot.days == 29 and self.policy.esfand_days == 30:
			if self.paid_days_of_month == self.snapshot.days:
				return Fraction(30, 29)
			if chosen(self.policy, "esfand_part") == m.EACH_DAY:
				return Fraction(30, 29)
		return Fraction(1)

	def missing_days(self, work):
		"""Missing hours as a part of a day."""
		if not work.shortfall_minutes:
			return Fraction(0)
		return Fraction(work.shortfall_minutes, 60) / (self.hours_in_day * self.segment.contracted_share)

	def wage_days(self, work):
		"""Paid days of the wage. Missing hours are a part of a day that is not paid."""
		days = work.paid_days * self.esfand - self.missing_days(work)
		if days < 0:
			raise CalculationError("On {0} more hours are missing than were to be worked.", work.site)
		return days

	def month_share(self, work, pay_item):
		"""How much of a monthly amount is due for the days of this part. Missing hours reduce it only when the policy says
		so (R4)."""
		share = self._month_share(work, pay_item)
		if share and work.shortfall_minutes and chosen(self.policy, "shortfall_reduces") == m.WITH_MONTHLY:
			share *= max(1 - self.missing_days(work) / work.paid_days, 0)
		return share

	def _month_share(self, work, pay_item):
		if not work.paid_days:
			return Fraction(0)
		method = self.policy.part_month
		if pay_item.part_month == m.NEVER_REDUCE:
			method = m.NOT_REDUCED
		elif pay_item.part_month == m.REDUCE and method == m.NOT_REDUCED:
			method = m.BY_MONTH_DAYS
		total = self.paid_days_of_month
		if method == m.BY_MONTH_DAYS:
			return Fraction(work.paid_days, self.snapshot.days)
		if method == m.BY_THIRTY and total < self.snapshot.days:
			return Fraction(work.paid_days, max(total, 30))
		return Fraction(work.paid_days, total)

	def day_of(self, amount, unit):
		"""One day of an amount, for a daily base. A monthly amount is divided as the policy says (R3)."""
		if unit == m.PER_DAY:
			return Fraction(amount)
		divisor = self.policy.daily_divisor
		if divisor == m.AS_PART_MONTH:
			divisor = m.BY_THIRTY if self.policy.part_month == m.BY_THIRTY else m.BY_MONTH_DAYS
		return Fraction(amount) / (30 if divisor == m.BY_THIRTY else self.snapshot.days)

	def daily_base(self, which):
		"""Fixed or total wage of one day."""

		def counts(pay_item):
			return pay_item.in_fixed_wage or (which == m.TOTAL_WAGE and pay_item.in_total_wage)

		total = Fraction(0)
		segment = self.segment
		if segment.wage and counts(self.items.of_rule(m.BASE)):
			hours = self.hours_in_day * segment.contracted_share if segment.contract == m.HOURLY else 1
			total += segment.wage * hours
		if segment.seniority and counts(self.items.of_rule(m.SENIORITY)):
			total += segment.seniority
		for pay_item, entry in self.orders.values():
			if pay_item.rule == m.GIVEN and counts(pay_item):
				total += self.day_of(entry.amount, entry.unit)
		for pay_item, amount, _approved in self.allowances.values():
			if counts(pay_item):
				total += self.day_of(amount, m.PER_MONTH)
		return total

	# ---- pay

	def _wage(self, work):
		segment = self.segment
		if segment.contract == m.FEE:
			return
		days = self.wage_days(work)
		if segment.contract == m.HOURLY:
			hours = Fraction(work.worked_minutes, 60)
			yield self.earned(
				self.items.of_rule(m.BASE),
				work,
				segment.wage * hours,
				{"hours": hours, "amount": segment.wage},
			)
		else:
			yield self.earned(
				self.items.of_rule(m.BASE), work, segment.wage * days, {"days": days, "amount": segment.wage}
			)
		if segment.seniority:
			yield self.earned(
				self.items.of_rule(m.SENIORITY),
				work,
				segment.seniority * days,
				{"days": days, "amount": segment.seniority},
			)

	def _order_pay(self, work):
		for pay_item, entry in self.orders.values():
			if pay_item.rule != m.GIVEN:
				continue
			if entry.unit == m.PER_DAY:
				days = self.wage_days(work) if pay_item.in_fixed_wage else Fraction(work.paid_days)
				yield self.earned(pay_item, work, entry.amount * days, {"days": days, "amount": entry.amount})
			else:
				share = self.month_share(work, pay_item)
				yield self.earned(
					pay_item, work, entry.amount * share, {"share": share, "amount": entry.amount}
				)

	def _allowance_pay(self, work):
		exempt = self.allowances_exempt
		for rule, (pay_item, amount, approved) in self.allowances.items():
			share = self.month_share(work, pay_item)
			inputs = {"share": share, "amount": amount}
			if rule == m.CHILD:
				inputs["children"] = self.segment.children
			yield self.earned(
				pay_item, work, amount * share, inputs, approved=approved * share, allowance_exempt=exempt
			)

	@property
	def allowances_exempt(self):
		if self.policy.allowances_in_tax == m.ALLOWANCES_TAXED:
			return False
		since = tuple(int(part) for part in self.policy.allowances_exempt_from.split("-"))
		month = (self.snapshot.year, self.snapshot.month)
		if since <= (*month, self.segment.first_day):
			return True
		if since <= (*month, self.segment.last_day):
			raise CalculationError("The month must be cut on {0}.", self.policy.allowances_exempt_from)
		return False

	def _mission(self, work):
		if not work.mission_days:
			return
		pay_item = self.items.of_rule(m.MISSION)
		amount = floor = self.daily_base(m.FIXED_WAGE)
		if pay_item.item in self.orders:
			amount = Fraction(self.orders[pay_item.item][1].amount)
			if amount < floor:
				raise CalculationError("{0} in the order is below the daily fixed wage.", pay_item.item)
		yield self.earned(
			pay_item, work, amount * work.mission_days, {"days": work.mission_days, "amount": amount}
		)

	def _premiums(self, work):
		for rule in (m.OVERTIME, m.NIGHT, m.FRIDAY, m.HOLIDAY):
			minutes = getattr(work, f"{rule}_minutes")
			if not minutes:
				continue
			factor = law.PREMIUMS[rule] if rule != m.HOLIDAY else 1 + chosen(self.policy, "holiday_premium")
			base = self.daily_base(chosen(self.policy, "premium_base"))
			hours_in_day = self.hours_in_day * self.segment.contracted_share
			hours = Fraction(minutes, 60)
			yield self.earned(
				self.items.of_rule(rule),
				work,
				hours * base / hours_in_day * factor,
				{"hours": hours, "base": base, "hours_in_day": hours_in_day, "factor": factor},
			)
		for pattern, days in work.shift_days.items():
			if days:
				base = self.daily_base(chosen(self.policy, "shift_base"))
				counted = days * self.esfand
				yield self.earned(
					self.items.of_rule(m.SHIFT),
					work,
					counted * base * law.SHIFTS[pattern],
					{"days": counted, "base": base, "factor": law.SHIFTS[pattern]},
				)
