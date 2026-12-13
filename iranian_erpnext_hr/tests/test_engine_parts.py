"""The small parts of the engine on their own. No site is needed."""

import unittest
from datetime import date
from fractions import Fraction

from iranian_erpnext_hr.engine.calculate import calculate
from iranian_erpnext_hr.engine.explain import explain, show
from iranian_erpnext_hr.engine.model import Snapshot
from iranian_erpnext_hr.engine.rounding import split, to_rial
from iranian_erpnext_hr.engine.segments import cut
from iranian_erpnext_hr.tests import golden


class TestRounding(unittest.TestCase):
	def test_half_goes_up_and_a_correction_mirrors_it(self):
		self.assertEqual([to_rial(Fraction(n, 2)) for n in (1, 2, 3, -1, -3)], [1, 1, 2, -1, -2])
		self.assertEqual(to_rial(Fraction(1, 3), "up"), 1)
		self.assertEqual(to_rial(Fraction(2, 3), "down"), 0)
		with self.assertRaises(ValueError):
			to_rial(1, "other")

	def test_parts_add_up(self):
		self.assertEqual(split(100, [Fraction(1)] * 3), [33, 33, 34])
		self.assertEqual(split(100, [Fraction(1), Fraction(2), Fraction(0)]), [33, 67, 0])
		with self.assertRaises(ValueError):
			split(100, [Fraction(0)])


class TestSegments(unittest.TestCase):
	start, end = date(2026, 4, 21), date(2026, 5, 21)

	def test_one_change(self):
		pieces = cut(
			self.start,
			self.end,
			{"wage": [(date(2025, 3, 21), 5), (date(2026, 5, 6), 6)], "site": [(self.start, "A")]},
		)
		self.assertEqual(
			pieces,
			[
				(self.start, date(2026, 5, 5), {"wage": 5, "site": "A"}),
				(date(2026, 5, 6), self.end, {"wage": 6, "site": "A"}),
			],
		)

	def test_a_change_to_the_same_value_does_not_cut(self):
		self.assertEqual(
			len(cut(self.start, self.end, {"wage": [(self.start, 5), (date(2026, 5, 6), 5)]})), 1
		)

	def test_before_the_first_value_there_is_none(self):
		pieces = cut(self.start, self.end, {"wage": [(date(2026, 5, 6), 5)]})
		self.assertEqual([values["wage"] for _first, _last, values in pieces], [None, 5])

	def test_the_later_entry_of_a_day_counts_and_later_months_do_not(self):
		pieces = cut(
			self.start, self.end, {"wage": [(self.start, 5), (self.start, 6), (date(2026, 6, 1), 7)]}
		)
		self.assertEqual(pieces, [(self.start, self.end, {"wage": 6})])


class TestSnapshot(unittest.TestCase):
	def read(self, **changes):
		return Snapshot.from_dict(golden.snapshot_of({"set": changes}, golden.common()))

	def test_floats_and_unknown_names_are_refused(self):
		with self.assertRaises(TypeError):
			self.read(**{"segments.0.wage": 5541850.0})
		with self.assertRaises(TypeError):
			self.read(**{"policy.holiday_premium": 0.4})
		with self.assertRaises(ValueError):
			self.read(**{"segments.0.wagee": 1})


class TestExplain(unittest.TestCase):
	def test_numbers(self):
		self.assertEqual(
			[show(value) for value in (1234567, Fraction(1, 2), Fraction(22, 3), "A")],
			["1,234,567", "0.5", "22/3", "A"],
		)

	def test_in_another_language(self):
		result = calculate(Snapshot.from_dict(golden.common()["snapshot"]))
		words = {"{days} days × {amount}": "{days} روز × {amount}"}
		self.assertEqual(explain(result.lines[0], lambda text: words[text]), "31 روز × 5,541,850")
		insurance = next(line for line in result.lines if line.item == "SSO_EE")
		self.assertTrue(explain(insurance).startswith("7% of 223,797,350"))
