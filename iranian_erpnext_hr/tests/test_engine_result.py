"""The result of a calculation. No site is needed."""

import unittest

from iranian_erpnext_hr.engine.result import DEDUCTION, EARNING, EMPLOYER, Line, Result


class TestResult(unittest.TestCase):
	def test_lines_of_one_item_are_added_up(self):
		result = Result(
			(
				Line(EARNING, "Base", 10),
				Line(EARNING, "Housing", 3),
				Line(EARNING, "Base", 5),
				Line(DEDUCTION, "Insurance", 4),
				Line(EMPLOYER, "Employer Insurance", 99),
			)
		)
		self.assertEqual(result.by_item(EARNING), {"Base": 15, "Housing": 3})
		self.assertEqual(list(result.by_item(EARNING)), ["Base", "Housing"])
		self.assertEqual(result.net, 14)

	def test_an_amount_is_a_whole_number(self):
		for amount in (1.5, 10.0, True, "10"):
			with self.assertRaises(TypeError):
				Line(EARNING, "Base", amount)

	def test_unknown_side(self):
		with self.assertRaises(ValueError):
			Line("other", "Base", 1)
