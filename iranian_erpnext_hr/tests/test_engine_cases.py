"""Every worked case against the engine, to the rial. No site is needed."""

import json
import unittest

from iranian_erpnext_hr.engine import checks, model
from iranian_erpnext_hr.engine.calculate import calculate
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.engine.explain import explain
from iranian_erpnext_hr.engine.model import Snapshot
from iranian_erpnext_hr.engine.result import SIDES
from iranian_erpnext_hr.tests import golden


def site_of(line):
	return line.site


def month_of(line):
	return "{}/{:02}".format(*line.month) if line.month else None


class TestCases(unittest.TestCase):
	maxDiff = None

	@classmethod
	def setUpClass(cls):
		cls.common = golden.common()
		cls.paid, cls.refused = [], []
		for group, case in golden.cases():
			entry = (
				f"{group}: {case['name']}",
				case,
				Snapshot.from_dict(golden.snapshot_of(case, cls.common)),
			)
			(cls.refused if "error" in case else cls.paid).append(entry)

	def test_amounts(self):
		for label, case, snapshot in self.paid:
			with self.subTest(label):
				result = calculate(snapshot)
				amounts = {}
				for side in SIDES:
					amounts.update(result.by_item(side))
				self.assertEqual(amounts, case["expect"])
				self.assertEqual(result.carried, case.get("carried", {}))
				self.assertEqual(result.net, case.get("net", result.net))
				if "insured_days" in case:
					self.assertEqual(
						sum(entry.days for entry in result.insured.values()), case["insured_days"]
					)
				self.assert_parts(result, case.get("sites", {}), site_of)
				self.assert_parts(result, case.get("months", {}), month_of)

	def assert_parts(self, result, expected, key):
		for item, parts in expected.items():
			found = {}
			for line in result.lines:
				if line.item == item and key(line) in parts:
					found[key(line)] = found.get(key(line), 0) + line.amount
			self.assertEqual(found, parts, item)

	def test_working(self):
		"""The numbers of a case are what its own working gives."""
		for label, case, _snapshot in self.paid:
			with self.subTest(label):
				self.assertEqual(golden.items_of(golden.work_out(case, self.common)), case["expect"])

	def test_refused(self):
		for label, case, snapshot in self.refused:
			with self.subTest(label):
				with self.assertRaises(CalculationError) as raised:
					calculate(snapshot)
				self.assertIn(case["error"], str(raised.exception))

	def test_always_true(self):
		"""Net pay is never negative, lines have amounts and an explanation, and a snapshot read back from JSON gives the same
		result."""
		for label, _case, snapshot in self.paid:
			with self.subTest(label):
				result = calculate(snapshot)
				self.assertGreaterEqual(result.net, 0)
				self.assertEqual(result.net % snapshot.net_multiple, 0)
				for line in result.lines:
					if line.rule != model.DIFFERENCE:
						self.assertGreater(line.amount, 0)
					self.assertTrue(explain(line))
				again = Snapshot.from_dict(json.loads(json.dumps(snapshot.to_dict())))
				self.assertEqual(again, snapshot)
				self.assertEqual(calculate(again), result)

	def test_every_choice_is_used(self):
		"""Each option of each switch of the policy has at least one case."""

		def used(name):
			return {getattr(snapshot.policy, name) for _label, _case, snapshot in self.paid} - {None}

		for name, allowed in checks.CHOICES.items():
			self.assertEqual(used(name), set(allowed) - {None}, name)
		self.assertEqual(used("esfand_days"), {29, 30})
		self.assertEqual({str(hours) for hours in used("hours_in_day")}, {"22/3", "733/100"})
		self.assertEqual(
			{
				choice
				for _label, _case, snapshot in self.paid
				for choice in snapshot.policy.part_time_allowances.values()
			},
			{model.BY_SHARE, model.IN_FULL},
		)
