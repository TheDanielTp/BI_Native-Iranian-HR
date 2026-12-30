"""Severance, unused leave and Eid of a settlement, with made-up figures (design 11.1). The days by reason are the
Labour Code's; every disputed choice comes from the policy's terms."""

import unittest
from dataclasses import replace
from fractions import Fraction

from iranian_erpnext_hr.engine import law
from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine import settlement as s
from iranian_erpnext_hr.engine.errors import CalculationError

TERMS = s.Terms(
	severance_base=m.FIXED_WAGE,
	yearly_severance=s.ON_ACCOUNT,
	service_by=s.BY_DAYS,
	eid_base=m.FIXED_WAGE,
	leave_pay_base=m.TOTAL_WAGE,
	leave_above_limit=s.IS_PAID,
)
CASE = s.Case(
	purpose=s.TERMINATION,
	terms=TERMS,
	fixed_daily=Fraction(4_000_000),
	total_daily=Fraction(5_000_000),
	minimum_daily=1_000_000,
	eid_days=60,
	eid_cap_days=90,
	reason=law.CONTRACT_END,
	service_days=730,
	service_months=Fraction(24),
)


def found(case):
	return {entry.rule: entry.amount for entry in s.amounts(case)}


class TestSettlement(unittest.TestCase):
	def test_severance_by_reason(self):
		self.assertEqual(found(CASE), {m.SEVERANCE: 30 * 4_000_000 * 2})
		self.assertEqual(found(replace(CASE, reason=law.DISABILITY))[m.SEVERANCE], 60 * 4_000_000 * 2)
		self.assertEqual(
			found(replace(CASE, reason=law.UNJUSTIFIED_DISMISSAL))[m.SEVERANCE], 45 * 4_000_000 * 2
		)

	def test_service_by_months(self):
		case = replace(CASE, terms=replace(TERMS, service_by=s.BY_MONTHS), service_months=Fraction(18))
		self.assertEqual(found(case)[m.SEVERANCE], 30 * 4_000_000 * 3 // 2)

	def test_resignation_and_death_need_the_policy(self):
		for reason, field in ((law.RESIGNATION, "resignation_days"), (law.DEATH, "death_days")):
			with self.subTest(reason=reason), self.assertRaises(CalculationError) as raised:
				s.amounts(replace(CASE, reason=reason))
			self.assertIn(field, str(raised.exception))
		answered = replace(CASE, reason=law.RESIGNATION, terms=replace(TERMS, resignation_days=Fraction(30)))
		self.assertEqual(found(answered)[m.SEVERANCE], 240_000_000)

	def test_what_was_paid_on_account_is_subtracted(self):
		self.assertEqual(found(replace(CASE, severance_paid=100_000_000))[m.SEVERANCE], 140_000_000)
		with self.assertRaises(CalculationError):
			s.amounts(replace(CASE, severance_paid=300_000_000))

	def test_yearly_severance_as_the_policy_says(self):
		yearly = replace(CASE, purpose=s.YEARLY, reason=None, service_days=365)
		self.assertEqual(found(yearly)[m.SEVERANCE], 120_000_000)
		not_yearly = replace(yearly, terms=replace(TERMS, yearly_severance=s.NOT_YEARLY))
		self.assertNotIn(m.SEVERANCE, found(not_yearly))
		with self.assertRaises(CalculationError):
			s.amounts(replace(yearly, terms=replace(TERMS, yearly_severance=None)))

	def test_unused_leave(self):
		self.assertEqual(found(replace(CASE, leave_days=Fraction(25, 2)))[m.LEAVE_PAY], 62_500_000)
		yearly = replace(CASE, purpose=s.YEARLY, reason=None, service_days=0, leave_days=Fraction(12))
		self.assertEqual(found(yearly)[m.LEAVE_PAY], 3 * 5_000_000, "only what is above the 9 days carried")
		lapses = replace(yearly, terms=replace(TERMS, leave_above_limit=s.LAPSES))
		self.assertNotIn(m.LEAVE_PAY, found(lapses))
		within = replace(yearly, leave_days=Fraction(8), terms=replace(TERMS, leave_above_limit=None))
		self.assertNotIn(m.LEAVE_PAY, found(within), "no question when nothing is above the limit")
		with self.assertRaises(CalculationError):
			s.amounts(replace(CASE, leave_days=Fraction(-1)))

	def test_the_eid_days_of_one_person(self):
		"""Six months are 30 days; the cap makes a day worth 90,000,000 / 60."""
		case = replace(CASE, service_days=0, eid_months=Fraction(6))
		for change, days, expected in (
			(s.MORE, 5, 52_500_000),
			(s.LESS, 5, 37_500_000),
			(s.INSTEAD, 60, 90_000_000),
			(s.INSTEAD, 0, None),
		):
			with self.subTest(change=change, days=days):
				changed = replace(case, eid_change=change, eid_change_days=Fraction(days))
				self.assertEqual(found(changed).get(m.EID), expected)
		with self.assertRaises(CalculationError):
			s.amounts(replace(case, eid_change=s.LESS, eid_change_days=Fraction(31)))

	def test_eid_is_capped_and_shared_by_months(self):
		case = replace(CASE, service_days=0, eid_months=Fraction(6))
		# 60 days of 4,000,000 is above 90 days of the minimum: 90,000,000 for a year, half of it for six months
		self.assertEqual(found(case), {m.EID: 45_000_000})
		self.assertEqual(found(replace(case, eid_paid=10_000_000)), {m.EID: 35_000_000})
		low = replace(case, fixed_daily=Fraction(1_000_000))
		self.assertEqual(found(low), {m.EID: 30_000_000})

	def test_liability_is_what_contract_end_would_pay(self):
		case = replace(CASE, purpose=s.YEARLY, reason=None, leave_days=Fraction(4), eid_months=Fraction(3))
		self.assertEqual(s.liability(case, s.SEVERANCE_KIND), 240_000_000)
		self.assertEqual(s.liability(case, s.LEAVE_KIND), 20_000_000)
		self.assertEqual(s.liability(case, s.EID_KIND), 22_500_000)


if __name__ == "__main__":
	unittest.main()
