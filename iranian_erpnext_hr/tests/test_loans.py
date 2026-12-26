"""Loans (design 15.10): instalments and their remainder, the limit of a type, and the status from the request to the last
instalment."""

import frappe
from frappe.utils import add_days, getdate

from iranian_erpnext_hr.inputs import plans
from iranian_erpnext_hr.patches import deduction_plan_status
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import self_service
from iranian_erpnext_hr.tests import fixtures as fx
from iranian_erpnext_hr.tests.test_month import MonthTestCase

COMPANY = "_Test Payroll Loans"
FIRST, SECOND, THIRD, FOURTH = (PayrollMonth(1470, number) for number in (1, 2, 3, 4))
NET = 221_340_000  # 238,000,000 less 7 %
LOAN = "_Test Loan"


class LoanTestCase(MonthTestCase):
	COMPANY, ABBR = COMPANY, "_TPN"

	def loan_type(self, **values):
		return fx.make_deduction_type(COMPANY, "Loan", "Loan", **values)

	def taken(self, month, person):
		return self.amounts(month, person, "deductions").get(LOAN, 0)

	def status(self, plan):
		return frappe.db.get_value(plans.PLAN, plan.name, "status")


class TestInstalments(LoanTestCase):
	def test_the_remainder_in_the_last_instalment(self):
		"""100,000,000 in three: 33,333,333 a month leaves one rial. Without a number it would be a fourth instalment."""
		person = self.hired("last")
		plan = fx.make_plan(person, self.loan_type(), FIRST.start, total=100_000_000, instalments=3)
		self.assertEqual((plan.amount, plan.remainder, plan.remainder_in), (33_333_333, 1, plans.LAST))
		taken = []
		for month in (FIRST, SECOND, THIRD):
			self.assertEqual(self.status(plan), plans.DEDUCTED)
			taken.append(self.taken(fx.run_month(COMPANY, month), person))
		self.assertEqual(taken, [33_333_333, 33_333_333, 33_333_334])
		self.assertEqual(self.status(plan), plans.REPAID)
		self.assertEqual(self.taken(fx.run_month(COMPANY, FOURTH), person), 0)

	def test_the_remainder_in_the_first_instalment(self):
		"""Rounded down to 1,000,000: 33 million a month, and the first one takes the million that is left."""
		person = self.hired("first")
		kind = self.loan_type(instalment_unit=1_000_000, remainder_in=plans.FIRST)
		plan = fx.make_plan(person, kind, FIRST.start, total=100_000_000, instalments=3)
		self.assertEqual(
			(plan.amount, plan.remainder, plan.remainder_in), (33_000_000, 1_000_000, plans.FIRST)
		)
		months = [fx.run_month(COMPANY, month) for month in (FIRST, SECOND, THIRD)]
		self.assertEqual(
			[self.taken(month, person) for month in months], [34_000_000, 33_000_000, 33_000_000]
		)
		self.assertEqual(self.status(plan), plans.REPAID)
		fx.step(months[2].reload(), "send_back", reason="Wrong work")
		self.assertEqual(self.status(plan), plans.DEDUCTED, "the last instalment is owed again")

	def test_the_first_instalment_after_a_pause(self):
		"""The remainder belongs to the first instalment that is due, not to the first month."""
		person = self.hired("paused")
		pause = {"from_date": FIRST.start, "to_date": FIRST.end, "reason": "Illness"}
		fx.make_plan(
			person,
			self.loan_type(remainder_in=plans.FIRST),
			FIRST.start,
			total=20_000_001,
			instalments=2,
			pauses=[pause],
		)
		taken = [self.taken(fx.run_month(COMPANY, month), person) for month in (FIRST, SECOND, THIRD)]
		self.assertEqual(taken, [0, 10_000_001, 10_000_000])

	def test_an_instalment_that_does_not_fit(self):
		"""The rest is carried, and the remainder is taken once, wherever it goes."""
		for place in (plans.FIRST, plans.LAST):
			with self.subTest(place):
				frappe.db.savepoint("before_loan")
				person = self.hired("poor")
				kind = self.loan_type()
				plan = fx.make_plan(
					person, kind, FIRST.start, total=500_000_001, instalments=2, remainder_in=place
				)
				self.assertEqual((plan.amount, plan.remainder_in), (250_000_000, place))
				taken = [self.taken(fx.run_month(COMPANY, month), person) for month in (FIRST, SECOND, THIRD)]
				self.assertEqual(taken, [NET, NET, 500_000_001 - 2 * NET])
				self.assertEqual(self.status(plan), plans.REPAID)
				frappe.db.rollback(save_point="before_loan")

	def test_what_was_repaid_before(self):
		person = self.hired("brought")
		plan = fx.make_plan(
			person, self.loan_type(), FIRST.start, total=50_000_000, repaid_before=30_000_000, instalments=3
		)
		self.assertEqual((plan.amount, plan.remainder), (6_666_666, 2))

	def test_what_makes_no_instalments(self):
		person = self.hired("refused")
		kind = self.loan_type(instalment_unit=1_000_000)
		for values, message in (
			({"instalments": 3}, "Enter the total"),
			({"instalments": 3, "total": 5_000_000, "repaid_before": 5_000_000}, "Enter the total"),
			({"instalments": -3, "total": 5_000_000}, "below zero"),
			({"instalments": 12, "total": 5_000_000}, "leaves nothing"),
			(
				{
					"instalments": 3,
					"total": 5_000_000,
					"amount_rule": "Percentage",
					"percent": 5,
					"percent_of": "Fixed Wage",
				},
				"fixed amount",
			),
		):
			with self.subTest(message), self.refused(message):
				fx.make_plan(person, kind, FIRST.start, submit=False, **values)

	def test_the_last_month_is_whole_also_after_submitting(self):
		person = self.hired("ends")
		plan = fx.make_plan(person, self.loan_type(), FIRST.start, amount=1_000_000)
		plan.to_date = add_days(FIRST.start, 9)
		plan.save()
		self.assertEqual(getdate(plan.reload().to_date), FIRST.end)
		self.assertEqual(self.taken(fx.run_month(COMPANY, FIRST), person), 1_000_000)


class TestLimit(LoanTestCase):
	def test_all_loans_of_a_type_count(self):
		person, other = self.hired("borrows"), self.hired("colleague")
		kind = self.loan_type(highest_loan=100_000_000)
		first = fx.make_plan(
			person, kind, FIRST.start, amount=10_000_000, total=90_000_000, repaid_before=20_000_000
		)
		self.assertFalse(first.cap_reason)
		fx.make_plan(other, kind, FIRST.start, amount=10_000_000, total=100_000_000)
		# 70 million are owed: 30 more reach the limit, one rial more needs a reason
		fx.make_plan(person, kind, SECOND.start, submit=False, amount=1_000_000, total=30_000_000)
		with self.refused("would owe"):
			fx.make_plan(person, kind, SECOND.start, amount=1_000_000, total=30_000_001)
		with self.refused("would owe"):
			fx.make_plan(person, kind, SECOND.start, amount=1_000_000, total=30_000_001, cap_reason=" ")
		above = fx.make_plan(
			person, kind, SECOND.start, amount=1_000_000, total=30_000_001, cap_reason="Illness in the family"
		)
		self.assertEqual(above.cap_reason, "Illness in the family")
		# what is repaid makes room again
		above.cancel()
		fx.run_month(COMPANY, FIRST)
		room = fx.make_plan(
			person, kind, SECOND.start, amount=1_000_000, total=40_000_000, cap_reason="Not needed"
		)
		self.assertFalse(room.cap_reason)

	def test_a_limit_needs_a_total(self):
		with self.refused("has a limit"):
			fx.make_plan(
				self.hired("open end"), self.loan_type(highest_loan=1_000), FIRST.start, amount=1_000_000
			)

	def test_only_loans_have_the_rules(self):
		kind = fx.make_deduction_type(
			COMPANY,
			"Savings",
			"Savings or Insurance",
			highest_loan=1_000,
			waits_for_payment=1,
			instalment_unit=10,
			remainder_in=plans.FIRST,
		)
		doc = frappe.get_doc(plans.TYPE, kind)
		self.assertEqual(
			(doc.highest_loan, doc.waits_for_payment, doc.instalment_unit, doc.remainder_in),
			(0, 0, 0, plans.LAST),
		)
		with self.refused("whole number"):
			self.loan_type(highest_loan=-1)


class TestStatus(LoanTestCase):
	def test_a_rejected_request_can_ask_again(self):
		person = self.hired("asks")
		plan = fx.make_plan(person, self.loan_type(), FIRST.start, submit=False, amount=1_000, total=5_000)
		self.assertEqual(self.status(plan), plans.REQUESTED)
		with self.refused("reason"):
			plan.reject(" ")
		plan.reject("Too much")
		self.assertEqual(self.status(plan), plans.REJECTED)
		self.assertEqual(plan.docstatus, 0)
		with self.refused("was rejected"):
			plan.reload().submit()
		plan.reload()
		plan.total = 4_000
		plan.save()
		self.assertEqual((self.status(plan), plan.rejection_reason), (plans.REQUESTED, "Too much"))
		plan.reload().submit()
		self.assertEqual((self.status(plan), plan.rejection_reason), (plans.DEDUCTED, None))
		with self.refused("Only a request"):
			plan.reject("Too late")
		plan.reload().cancel()
		self.assertEqual(self.status(plan), plans.CANCELLED)

	def test_a_request_that_is_no_longer_allowed_can_be_rejected(self):
		"""Another loan reached the limit, or the type was disabled or changed since: likely reasons to reject it."""
		person = self.hired("no longer")
		kind = self.loan_type(highest_loan=100_000_000)
		first, second = (
			fx.make_plan(person, kind, FIRST.start, submit=False, total=80_000_000, instalments=3)
			for _number in range(2)
		)
		first.submit()
		second.reload()
		second.total = 1_000  # what was typed and not saved is not part of the request
		second.reject("Over the limit")
		second.reload()
		self.assertEqual((second.status, second.total), (plans.REJECTED, 80_000_000))
		with self.refused("would owe"):
			second.save()
		second.reload().delete()
		third = fx.make_plan(person, kind, FIRST.start, submit=False, total=1_000_000, instalments=3)
		doc = frappe.get_doc(plans.TYPE, kind)
		doc.update({"disabled": 1, "instalment_unit": 1_000}).save()
		third.reload().reject("No longer offered")
		third.reload()
		self.assertEqual((third.status, third.amount, third.remainder), (plans.REJECTED, 333_333, 1))

	def test_only_who_may_approve_may_reject(self):
		plan = fx.make_plan(self.hired("asks"), self.loan_type(), FIRST.start, submit=False, amount=1_000)
		with self.set_user(fx.make_user("loan clerk", "Payroll User", company=COMPANY)):
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc(plans.PLAN, plan.name).reject("No")

	def test_nothing_is_deducted_before_the_loan_is_paid(self):
		person = self.hired("waits")
		plan = fx.make_plan(
			person,
			self.loan_type(waits_for_payment=1, remainder_in=plans.FIRST),
			FIRST.start,
			total=20_000_001,
			instalments=2,
		)
		self.assertEqual(self.status(plan), plans.WAITING)
		self.assertEqual(self.taken(fx.run_month(COMPANY, FIRST), person), 0)
		plan.reload()
		plan.paid_on = add_days(SECOND.start, 5)
		with self.refused("cannot be in the future"):
			plan.save()
		second = fx.run_month(COMPANY, SECOND, until="Calculated")
		with self.freeze_time(add_days(SECOND.start, 6)):
			plan.reload()
			plan.paid_on = add_days(FIRST.start, 5)
			frappe.db.savepoint("before_refusal")
			with self.refused("is Approved"):  # that month was paid without it
				plan.save()
			frappe.db.rollback(save_point="before_refusal")
			plan.reload()
			plan.paid_on = add_days(SECOND.start, 5)
			plan.save()
		self.assertEqual(self.status(plan), plans.DEDUCTED)
		slip = fx.slip_of(second, person)
		self.assertTrue(slip.ir_outdated)
		fx.step(second.reload(), "calculate")
		self.assertEqual(self.taken(second, person), 10_000_001)

	def test_a_plan_keeps_what_its_type_said(self):
		person, kind = self.hired("keeps"), self.loan_type()
		plan = fx.make_plan(person, kind, FIRST.start, amount=1_000_000, total=5_000_000)
		doc = frappe.get_doc(plans.TYPE, kind)
		doc.waits_for_payment = 1
		doc.save()
		self.assertEqual(self.taken(fx.run_month(COMPANY, FIRST), person), 1_000_000)
		plan.reload()
		plan.note = "_Test"
		plan.save()
		self.assertEqual(self.status(plan), plans.DEDUCTED)

	def test_a_plan_that_ended(self):
		plan = fx.make_plan(
			self.hired("ended"), self.loan_type(), FIRST.start, amount=1_000, to_date=FIRST.end
		)
		plans.refresh_ended()
		self.assertEqual(self.status(plan), plans.DEDUCTED)
		with self.freeze_time(SECOND.start):
			plans.refresh_ended()
		self.assertEqual(self.status(plan), plans.ENDED)

	def test_the_status_of_older_plans(self):
		person, kind = self.hired("older"), self.loan_type()
		draft = fx.make_plan(person, kind, FIRST.start, submit=False, amount=1_000)
		running = fx.make_plan(person, kind, FIRST.start, amount=1_000)
		repaid = fx.make_plan(person, kind, FIRST.start, amount=1_000, total=1_000, repaid_before=1_000)
		cancelled = fx.make_plan(person, kind, FIRST.start, amount=1_000)
		cancelled.cancel()
		found = (draft, running, repaid, cancelled)
		for plan in found:
			frappe.db.set_value(plans.PLAN, plan.name, "status", plans.REQUESTED)
		deduction_plan_status.execute()
		self.assertEqual(
			[self.status(plan) for plan in found],
			[plans.REQUESTED, plans.DEDUCTED, plans.REPAID, plans.CANCELLED],
		)

	def test_an_employee_sees_the_balance(self):
		user = fx.make_user("loan reader", "Employee")
		person = self.hired("sees", person={"user_id": user})
		plan = fx.make_plan(person, self.loan_type(), FIRST.start, amount=1_000_000, total=5_000_000)
		fx.run_month(COMPANY, FIRST)
		with self.set_user(user):
			row = self_service.overview()["loans"][0]
		self.assertEqual(
			(row["name"], row["total"], row["balance"], row["status"]),
			(plan.name, 5_000_000, 4_000_000, plans.DEDUCTED),
		)
