"""The table of 8.3 in the design, one document after the other, and the recalculation of months that are closed."""

import frappe
from frappe.utils import add_days

from iranian_erpnext_hr.payroll import locks, run
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.records import ACTIVE, RECORD, SUPERSEDED
from iranian_erpnext_hr.snapshot import choices
from iranian_erpnext_hr.tests import fixtures as fx
from iranian_erpnext_hr.tests.test_month import MonthTestCase

COMPANY = "_Test Payroll Locks"
FIRST, SECOND, THIRD = (PayrollMonth(1470, number) for number in (1, 2, 3))
LOCKED = "cannot be changed: the inputs of"


class LockTestCase(MonthTestCase):
	COMPANY, ABBR = COMPANY, "_TPL"

	def outdated(self, month):
		return {
			row.employee
			for row in frappe.get_all(
				"Salary Slip",
				{"company": COMPANY, "start_date": month.start_date, "docstatus": 0, "ir_outdated": 1},
				["employee"],
			)
		}

	def changes(self, month):
		return [
			(row.reference_doctype, row.employee) for row in month.reload().changes if not row.recalculation
		]


class TestInputsOfAMonth(LockTestCase):
	def test_work_batches_and_additional_salary(self):
		person = self.hired("inputs")
		month = fx.open_month(COMPANY, FIRST)
		batch = fx.make_batch(month, (person, "BONUS", 1_000_000))
		values = {"doctype": "Additional Salary", "employee": person, "company": COMPANY, "currency": "IRR"}
		values.update({"salary_component": fx.item("BONUS"), "overwrite_salary_structure_amount": 0})
		extra = frappe.get_doc({**values, "amount": 1_000, "payroll_date": FIRST.start}).insert()
		extra.submit()
		waiting = frappe.get_doc({**values, "amount": 2_000, "payroll_date": FIRST.start}).insert()
		fx.attend(month)
		summary = frappe.get_last_doc("Monthly Work Summary", {"payroll_month": month.name})
		new_summary = {"doctype": "Monthly Work Summary", "payroll_month": month.name}
		new_summary.update(
			{"site": fx.make_site(COMPANY, "Other"), "rows": [{"employee": person, "days": 1}]}
		)
		for status in ("Inputs Approved", "Calculated", "Approved", "Closed"):
			step = {"Inputs Approved": "approve_inputs", "Calculated": "calculate", "Closed": "close"}.get(
				status
			)
			fx.step(month, step) if step else fx.approve(month)
			self.assertEqual(month.status, status)
			for what, action in (
				("a new summary", lambda: frappe.get_doc(new_summary).insert()),
				("cancel a summary", lambda: summary.reload().cancel()),
				("a new batch", lambda: fx.make_batch(month, (person, "BONUS", 1))),
				("cancel a batch", lambda: batch.reload().cancel()),
				("submit Additional Salary", lambda: waiting.reload().submit()),
				("cancel Additional Salary", lambda: extra.reload().cancel()),
			):
				with self.subTest(status=status, what=what), self.refused(LOCKED):
					action()

	def test_after_sending_back_they_change_again(self):
		person = self.hired("again")
		month = fx.run_month(COMPANY, FIRST)
		fx.step(month, "send_back", reason="Wrong work")
		self.assertEqual(month.status, "Inputs Approved")
		fx.step(month, "send_back", reason="Wrong work")
		self.assertEqual(month.status, "Open")
		frappe.get_last_doc("Monthly Work Summary", {"payroll_month": month.name}).cancel()
		fx.attend(month, {person: {"absence": 1}})
		fx.go_on(month)
		self.assertEqual(fx.slip_of(month, person).payment_days, 30)


class TestTermsOfAPerson(LockTestCase):
	def setUp(self):
		super().setUp()
		child = {
			"relation": "Child",
			"person_name": "One",
			"birth_date": add_days(FIRST.start, -1000),
			"for_child": 1,
		}
		self.person = self.hired("terms", person={"ir_dependants": [child]})
		self.other = self.hired("other")
		self.kind = fx.make_deduction_type(COMPANY, "Loan", "Loan")

	def child_leaves(self):
		employee = frappe.get_doc("Employee", self.person)
		employee.ir_dependants[0].to_date = add_days(FIRST.start, 4)
		employee.save()

	def insurance_changes(self):
		employee = frappe.get_doc("Employee", self.person)
		employee.ir_insurance_periods[0].to_date = add_days(FIRST.start, 9)
		employee.append("ir_insurance_periods", {"status": "Retired", "from_date": add_days(FIRST.start, 10)})
		employee.save()

	def tax_changes(self):
		employee = frappe.get_doc("Employee", self.person)
		employee.ir_tax_periods[0].to_date = add_days(FIRST.start, -1)
		employee.append("ir_tax_periods", {"status": "Other Employer", "from_date": FIRST.start})
		employee.save()

	def promoted(self):
		fx.make_order(self.person, "Promotion", effective_from=add_days(FIRST.start, 10), wage=7_000_000)

	def borrowed(self):
		fx.make_plan(self.person, self.kind, FIRST.start, amount=1_000_000)

	def test_while_it_is_calculated_the_slip_is_outdated(self):
		month = fx.run_month(COMPANY, FIRST, until="Calculated")
		self.assertFalse(self.outdated(month))
		for change in (
			self.promoted,
			self.child_leaves,
			self.insurance_changes,
			self.tax_changes,
			self.borrowed,
		):
			with self.subTest(change.__name__):
				frappe.db.savepoint("before_change")
				change()
				self.assertEqual(self.outdated(month), {self.person})
				self.assertEqual(self.changes(month), [])
				fx.approve(month, ["Something changed after the calculation"])
				frappe.db.rollback(save_point="before_change")
				frappe.clear_cache()

	def test_outdated_slips_are_calculated_again(self):
		month = fx.run_month(COMPANY, FIRST, until="Calculated")
		before = self.net(month, self.person), fx.slip_of(month, self.other).modified
		self.borrowed()
		fx.step(month, "calculate")
		self.assertEqual(self.net(month, self.person), before[0] - 1_000_000)
		self.assertEqual(fx.slip_of(month, self.other).modified, before[1], "only what is outdated")
		fx.approve(month)

	def test_an_approved_month_is_sent_back_first(self):
		fx.run_month(COMPANY, FIRST)
		for change in (
			self.promoted,
			self.child_leaves,
			self.insurance_changes,
			self.tax_changes,
			self.borrowed,
		):
			with self.subTest(change.__name__), self.refused("is Approved"):
				change()

	def test_a_closed_month_remembers(self):
		month = fx.run_month(COMPANY, FIRST, until="Closed")
		for change, doctype in (
			(self.promoted, "Personnel Order"),
			(self.child_leaves, "Employee"),
			(self.insurance_changes, "Employee"),
			(self.tax_changes, "Employee"),
		):
			with self.subTest(change.__name__):
				frappe.db.savepoint("before_change")
				change()
				self.assertEqual(self.changes(month), [(doctype, self.person)])
				self.assertTrue(month.needs_recalculation)
				frappe.db.rollback(save_point="before_change")
				frappe.clear_cache()
		# what is deducted from a paid month cannot be deducted again
		with self.refused("is Closed"):
			self.borrowed()

	def test_a_change_that_is_taken_back_is_forgotten(self):
		month = fx.run_month(COMPANY, FIRST, until="Closed")
		self.promoted()
		self.assertTrue(month.reload().needs_recalculation)
		frappe.get_last_doc("Personnel Order", {"employee": self.person}).cancel()
		self.assertEqual(self.changes(month), [])
		self.assertFalse(month.needs_recalculation)

	def test_what_belongs_to_later_months_is_free(self):
		month = fx.run_month(COMPANY, FIRST)
		fx.make_order(self.person, "Promotion", effective_from=SECOND.start, wage=7_000_000)
		fx.make_plan(self.person, self.kind, SECOND.start, amount=1_000_000)
		employee = frappe.get_doc("Employee", self.person)
		employee.ir_dependants[0].to_date = add_days(SECOND.start, 4)
		employee.save()
		self.assertEqual(self.changes(month), [])


class TestVersionsAndSlips(LockTestCase):
	def test_parameters_and_policy(self):
		person = self.hired("versions")
		month = fx.run_month(COMPANY, FIRST, until="Calculated")

		def wage():
			fx.make_parameter_set("Wage", FIRST.start, housing=40_000_000)

		def policy():
			fx.make_policy(COMPANY, FIRST.start, insurance_in_tax="Deduct Nothing")

		for status in ("Calculated", "Approved", "Closed"):
			if status != "Calculated":
				fx.approve(month) if status == "Approved" else fx.step(month, "close")
			for change, doctype in ((wage, "Payroll Parameter Set"), (policy, "Payroll Policy")):
				with self.subTest(status=status, change=doctype):
					frappe.db.savepoint("before_change")
					change()
					outdated, remembered = self.outdated(month), self.changes(month)
					if status == "Calculated":
						self.assertEqual((outdated, remembered), ({person}, []))
					else:
						self.assertEqual((outdated, remembered), (set(), [(doctype, None)]))
					frappe.db.rollback(save_point="before_change")
					frappe.clear_cache()

	def test_an_approved_month_that_is_sent_back_takes_the_change_in(self):
		person = self.hired("back")
		month = fx.run_month(COMPANY, FIRST)
		fx.make_parameter_set("Wage", FIRST.start, housing=40_000_000)
		self.assertTrue(month.reload().needs_recalculation)
		fx.step(month, "send_back", reason="New allowance")
		self.assertFalse(month.needs_recalculation)
		fx.step(month, "calculate")
		self.assertEqual(self.amounts(month, person)[fx.item("HOUSING")], 40_000_000)

	def test_slips_and_their_entry(self):
		person = self.hired("slips")
		month = fx.run_month(COMPANY, FIRST, until="Calculated")
		for status in ("Calculated", "Approved", "Closed"):
			if status != "Calculated":
				fx.approve(month) if status == "Approved" else fx.step(month, "close")
			slip = fx.slip_of(month, person)
			entry = frappe.get_doc("Payroll Entry", slip.payroll_entry)
			actions = [slip.save, slip.submit, slip.delete] if status == "Calculated" else [slip.cancel]
			actions.append(entry.cancel if entry.docstatus == 1 else entry.delete)
			for action in actions:
				with (
					self.subTest(status=status, action=action.__qualname__),
					self.refused("Payroll Month only"),
				):
					action()
				slip.reload()
		with self.refused("never opens again"):
			run.start(month.name, "send_back", reason="Test")

	def test_slips_from_before_can_be_cancelled(self):
		"""Made before Iranian payroll was turned on: they belong to no month and would block it."""
		for doctype in ("Payroll Entry", "Salary Slip"):
			doc = frappe.get_doc({"doctype": doctype, "company": COMPANY, "name": f"_Test before {doctype}"})
			for method in ("before_cancel", "on_trash"):
				locks.only_by_month(doc, method)
			with self.subTest(doctype=doctype), self.refused("Payroll Month only"):
				locks.only_by_month(doc, "before_validate")


class TestRecalculation(LockTestCase):
	def setUp(self):
		super().setUp()
		fx.make_policy(
			COMPANY,
			FIRST.start,
			difference_insured_in="The Month They Belong To",
			difference_taxed_in="The Month They Belong To",
		)
		settings = frappe.get_doc("Payroll Company Settings", COMPANY)
		settings.overpayment_type = fx.make_deduction_type(COMPANY, "Overpaid", "Advance")
		settings.save()
		self.person = self.hired("example four")
		self.rich = self.hired("pays tax", wage=20_000_000)

	def recalculate(self, payment, *months, people=(), submit=True, expected=(), **values):
		doc = frappe.get_doc(
			{
				"doctype": "Payroll Recalculation",
				"company": COMPANY,
				"reason": "Test",
				"payment_month": payment.name,
				"months": [{"payroll_month": month.name} for month in months],
				"employees": [{"employee": employee} for employee in people],
				"recovery_months": 1,
				**values,
			}
		).insert()
		self.assertFalse(doc.calculate())
		doc.reload()
		found = [row.message for row in doc.problems]
		self.assertEqual(len(found), len(expected), found)
		for text, message in zip(expected, found, strict=True):
			self.assertIn(text, message)
		return doc.submit() if submit else doc

	def closed_with_housing(self, amount):
		fx.make_parameter_set("Wage", FIRST.start, housing=amount)
		return fx.run_month(COMPANY, FIRST, until="Closed")

	def new_housing(self, amount):
		fx.make_parameter_set("Wage", FIRST.start, housing=amount, issued_on=add_days(FIRST.start, 40))

	def test_example_4_upwards(self):
		first = self.closed_with_housing(9_000_000)
		before = {person: fx.record_of(first, person).result for person in (self.person, self.rich)}
		self.new_housing(30_000_000)
		second = fx.open_month(COMPANY, SECOND)
		doc = self.recalculate(second, first)
		self.assertEqual((doc.total_to_pay, doc.total_to_recover), (42_000_000, 0))
		self.assertEqual({row.difference for row in doc.people}, {21_000_000})
		self.assertFalse(first.reload().needs_recalculation)
		fx.attend(second)
		fx.go_on(second)
		difference = frappe.db.get_value(
			"Payroll Policy Item", {"rule": "Difference of Earlier Months"}, "salary_component"
		)
		self.assertEqual(self.amounts(second, self.person)[difference], 21_000_000)
		# the month itself: 7 % of 238,000,000 = 16,660,000; 47,600,000; 7,140,000
		self.assertEqual(
			self.amounts(second, self.person, "deductions"), {fx.item("SSO_EE"): 16_660_000 + 1_470_000}
		)
		self.assertEqual(
			self.amounts(second, self.person, "employer_contributions"),
			{fx.item("SSO_ER"): 47_600_000 + 4_200_000, fx.item("SSO_UN"): 7_140_000 + 630_000},
		)
		self.assertEqual(self.net(second, self.person), 238_000_000 - 16_660_000 + 21_000_000 - 1_470_000)
		# 672,000,000: insurance 47,040,000, tax 10 % of 224,960,000; the difference: 10 % of 19,530,000
		self.assertEqual(
			self.amounts(second, self.rich, "deductions")[fx.item("TAX")], 22_496_000 + 1_953_000
		)
		for person, result in before.items():
			self.assertEqual(fx.record_of(first, person).result, result, "a closed month never changes")

		fx.step(second, "close")
		third = fx.open_month(COMPANY, THIRD)
		for months in ((first,), (first, second)):
			again = self.recalculate(third, *months, people=(self.person, self.rich), submit=False)
			self.assertEqual((again.people, again.rows), ([], []), "running it again gives no difference")
			again.delete()

	def test_example_4_downwards(self):
		first = self.closed_with_housing(30_000_000)
		self.new_housing(9_000_000)
		second = fx.open_month(COMPANY, SECOND)
		doc = self.recalculate(second, first, recovery_months=2)
		# net: 21,000,000 - 1,470,000, and less 10 % tax
		recover = {row.employee: row.to_recover for row in doc.people}
		self.assertEqual(recover, {self.person: 19_530_000, self.rich: 17_577_000})
		fx.attend(second)
		fx.go_on(second)
		third = fx.run_month(COMPANY, THIRD)
		for month, amount in ((second, 9_765_000), (third, 9_765_000)):
			self.assertEqual(self.amounts(month, self.person, "deductions")["_Test Overpaid"], amount)
		self.assertEqual(
			self.amounts(third, self.rich, "deductions")["_Test Overpaid"], 17_577_000 - 8_788_500
		)
		fx.step(second, "close")
		fx.step(third, "close")
		fourth = fx.open_month(COMPANY, PayrollMonth(1470, 4))
		again = self.recalculate(fourth, first, people=(self.person, self.rich), submit=False)
		self.assertFalse(again.people)

	def test_an_overpayment_left_to_be_settled_by_hand(self):
		"""Design 15.9, R8: a policy may refuse to turn an overpaid month into a deduction plan."""
		first = self.closed_with_housing(30_000_000)
		self.new_housing(9_000_000)
		second = fx.open_month(COMPANY, SECOND)
		for name in frappe.get_all("Payroll Policy", {"company": COMPANY, "docstatus": 1}, pluck="name"):
			frappe.db.set_value("Payroll Policy", name, "overpayment", choices.OVERPAID_BY_HAND)
		doc = self.recalculate(second, first, submit=False, expected=("settled by hand", "settled by hand"))
		self.assertFalse(doc.people)

	def test_a_second_change_starts_from_the_first(self):
		first = self.closed_with_housing(9_000_000)
		self.new_housing(30_000_000)
		second = fx.open_month(COMPANY, SECOND)
		self.recalculate(second, first)
		fx.make_parameter_set("Wage", FIRST.start, housing=40_000_000, issued_on=add_days(FIRST.start, 50))
		self.recalculate(
			second, first, submit=False, expected=["is not paid yet", "is not paid yet"]
		).delete()
		fx.attend(second)
		fx.go_on(second)
		third = fx.open_month(COMPANY, THIRD)
		doc = self.recalculate(third, first)
		self.assertEqual({row.difference for row in doc.people}, {10_000_000})
		fx.attend(third)
		fx.go_on(third)
		taken = self.amounts(third, self.person, "deductions")[fx.item("SSO_EE")]
		self.assertEqual(taken, 17_360_000 + 700_000)  # 7 % of 248,000,000 and of 10,000,000

	def test_an_order_concerns_one_person(self):
		first = self.closed_with_housing(30_000_000)
		fx.make_order(self.person, "Promotion", effective_from=add_days(FIRST.start, 21), wage=7_000_000)
		second = fx.open_month(COMPANY, SECOND)
		doc = self.recalculate(second, first)
		self.assertEqual([(row.employee, row.difference) for row in doc.people], [(self.person, 10_000_000)])

	def test_work_that_was_wrong(self):
		first = fx.run_month(COMPANY, FIRST, until="Closed", work={self.person: {"absence": 1}})
		correction = frappe.get_doc(
			{
				"doctype": "Monthly Work Summary",
				"payroll_month": first.name,
				"site": fx.make_site(COMPANY),
				"correction": 1,
				"rows": [{"employee": self.person, "days": 31}],
			}
		).insert()
		correction.submit()
		self.assertEqual(self.changes(first), [("Monthly Work Summary", self.person)])
		second = fx.open_month(COMPANY, SECOND)
		doc = self.recalculate(second, first)
		# one day: 6,000,000 + 967,742 + 709,677
		self.assertEqual([row.difference for row in doc.people], [7_677_419])

	def test_two_drafts_of_the_same_difference(self):
		first = self.closed_with_housing(9_000_000)
		self.new_housing(30_000_000)
		second = fx.open_month(COMPANY, SECOND)
		drafts = [self.recalculate(second, first, submit=False) for _number in range(2)]
		drafts[0].submit()
		with self.refused("changed after the calculation"):
			drafts[1].submit()
		drafts[1].reload().delete()
		drafts[0].reload().cancel()
		self.assertTrue(first.reload().needs_recalculation)
		status = frappe.get_all(RECORD, {"recalculation": drafts[0].name}, pluck="status")
		self.assertEqual(set(status), {SUPERSEDED})
		again = self.recalculate(second, first)
		self.assertEqual(again.total_to_pay, 42_000_000)
		self.assertEqual(frappe.db.count(RECORD, {"recalculation": again.name, "status": ACTIVE}), 2)
		fx.attend(second)
		fx.step(second, "approve_inputs")
		with self.refused(LOCKED):
			again.reload().cancel()

	def test_what_is_refused(self):
		first = fx.run_month(COMPANY, FIRST)
		second = fx.open_month(COMPANY, SECOND)
		with self.refused("Only a filed or closed month"):
			self.recalculate(second, first)
		with self.refused("Only a filed or closed month"):
			self.recalculate(second, second)
		fx.step(first, "close")
		self.assertEqual(locks.month_on(COMPANY, FIRST.start).status, "Closed")
		with self.refused("listed twice"):
			self.recalculate(second, first, first)
		draft = self.recalculate(second, first, submit=False)
		self.promote_late()
		with self.refused("changed after the calculation"):
			draft.reload().submit()

	def promote_late(self):
		fx.make_order(self.person, "Promotion", effective_from=add_days(FIRST.start, 21), wage=7_000_000)

	def test_somebody_who_left_is_listed(self):
		first = fx.run_month(COMPANY, FIRST, until="Closed")
		fx.make_order(self.person, "End", last_day=FIRST.end)
		self.new_housing(40_000_000)
		second = fx.open_month(COMPANY, SECOND)
		doc = self.recalculate(second, first, expected=["has left"])
		self.assertEqual([row.employee for row in doc.people], [self.rich])
		self.assertTrue(first.reload().needs_recalculation, "one person is still open")
