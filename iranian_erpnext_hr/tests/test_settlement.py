"""Settlements and provisions (design 11): what is owed when work ends or a year is settled, posted and paid like a
month, and provisions whose account always equals the liability worked out again."""

from fractions import Fraction

import frappe
from frappe.utils import add_days

from iranian_erpnext_hr.engine.rounding import to_rial
from iranian_erpnext_hr.iranian_erpnext_hr.report.group_headcount_and_cost import group_headcount_and_cost
from iranian_erpnext_hr.posting import owed
from iranian_erpnext_hr.settlement import bulk, case
from iranian_erpnext_hr.snapshot import choices
from iranian_erpnext_hr.tests import fixtures as fx
from iranian_erpnext_hr.tests.test_posting import COMPANY, MONTH, PostingCase, make_account

EID_OF_A_MONTH = to_rial(Fraction(60 * fx.DAILY_WAGE, 12))  # of somebody at the minimum wage
CAPPED_EID_OF_A_MONTH = to_rial(
	Fraction(90 * fx.DAILY_WAGE, 12)
)  # 60 days of a high wage are above 90 of the minimum


class SettlementCase(PostingCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.accounts.provision_expense = make_account("Provision Expense", "Expense", "Expense Account")
		cls.accounts.provision = make_account("Provisions", "Liability")
		account_set = frappe.get_doc("Payroll Account Set", cls.account_set)
		account_set.append(
			"rows", {"purpose": "Provision Expense", "expense_account": cls.accounts.provision_expense}
		)
		account_set.append(
			"rows", {"purpose": "Provision Liability", "liability_account": cls.accounts.provision}
		)
		account_set.save()

	def settlement(self, employee, purpose="Termination", submit=True, **values):
		doc = frappe.get_doc(
			{
				"doctype": "Employee Settlement",
				"employee": employee,
				"purpose": purpose,
				"settlement_date": MONTH.end,
				"reason": "Contract End" if purpose == "Termination" else None,
				**values,
			}
		).insert()
		ok = doc.calculate()
		doc.reload()
		if submit:
			self.assertTrue(ok, [row.message for row in doc.problems])
			doc.submit()
		return doc

	def leaves(self, employee):
		frappe.db.set_value("Employee", employee, {"relieving_date": MONTH.end, "status": "Left"})

	def post(self, source_field, name):
		posting = frappe.get_doc("Payroll Posting", {source_field: name, "docstatus": 0})
		self.assertTrue(posting.check(), [row.message for row in posting.problems])
		posting.submit()
		return posting

	def amounts(self, doc):
		return {row.rule: row.amount for row in doc.lines}


class TestSettlement(SettlementCase):
	def test_termination_is_calculated_posted_and_paid(self):
		self.posted()
		person = self.employees[3]  # has a loan
		self.leaves(person)
		doc = self.settlement(person, leave_days=5)
		severance = to_rial(30 * fx.DAILY_WAGE * Fraction(MONTH.days, 365))
		self.assertEqual(
			self.amounts(doc), {"severance": severance, "leave_pay": 5 * fx.DAILY_WAGE, "eid": EID_OF_A_MONTH}
		)
		self.assertEqual(
			(doc.service_from, doc.service_to, doc.service_days), (MONTH.start, MONTH.end, MONTH.days)
		)
		self.assertEqual(doc.total_tax, 0, "severance and leave are exempt, Eid is within its limit")
		self.assertEqual(doc.total_deductions, 45_000_000, "what is left of the loan")
		self.assertEqual(doc.net_pay, doc.total_earnings - 45_000_000)
		self.assertEqual(frappe.db.get_value("Payroll Calculation Record", doc.record, "status"), "Active")

		self.post("employee_settlement", doc.name)
		a = self.accounts
		self.assertEqual(
			self.balance(a.loans), 50_000_000, "the whole loan is repaid: 5,000,000 by the slip, the rest now"
		)
		payment = self.payment(kind="Settlement", method="A Percentage", percent=50)
		self.assertEqual(
			[(row.employee, row.employee_settlement) for row in payment.rows], [(person, doc.name)]
		)
		self.payment(kind="Settlement", method="All Owed")
		self.assertFalse(any(row.owed for row in owed.settlements_owed(COMPANY).values()))
		with self.assertRaises(frappe.ValidationError):
			doc.reload().cancel()

	def test_a_termination_may_leave_the_loan_receivable(self):
		"""Design 15.9, R9: the policy may leave loans and advances out of a termination."""
		self.posted()
		person = self.employees[3]  # has a loan
		self.leaves(person)
		for name in frappe.get_all("Payroll Policy", {"company": COMPANY, "docstatus": 1}, pluck="name"):
			frappe.db.set_value("Payroll Policy", name, "termination_debts", choices.NOT_DEDUCTED)
		doc = self.settlement(person, leave_days=5)
		self.assertEqual(doc.total_deductions, 0)
		self.assertEqual(doc.net_pay, doc.total_earnings)

	def test_a_loan_that_was_never_paid_is_not_recovered(self):
		"""Design 15.10: it was approved, but the person never got the money."""
		self.posted()
		person = self.employees[3]  # has a loan
		loan = frappe.db.get_value("Payroll Deduction Plan", {"employee": person, "docstatus": 1})
		self.leaves(person)
		self.assertTrue(self.settlement(person, leave_days=5, submit=False).total_deductions)
		frappe.db.set_value("Payroll Deduction Plan", loan, "waits_for_payment", 1)
		doc = self.settlement(person, leave_days=5)
		self.assertEqual(doc.total_deductions, 0)

	def test_unanswered_questions_stop_the_settlement(self):
		self.posted()
		self.leaves(self.employees[2])
		doc = self.settlement(self.employees[2], reason="Death", submit=False)
		self.assertIn("death_days", doc.problems[0].message)
		with self.assertRaises(frappe.ValidationError):
			doc.submit()

	def test_yearly_settlements_in_bulk_then_a_termination(self):
		self.posted()
		names = bulk.make_yearly(COMPANY, str(MONTH.end))
		self.assertEqual(len(names), 4)
		yearly = frappe.get_doc("Employee Settlement", {"employee": self.employees[2], "purpose": "Yearly"})
		severance = to_rial(30 * fx.DAILY_WAGE * Fraction(MONTH.days, 365))
		self.assertEqual(self.amounts(yearly), {"severance": severance, "eid": EID_OF_A_MONTH})
		self.assertFalse(yearly.problems)
		for name in names:
			frappe.get_doc("Employee Settlement", name).submit()
		# on account: a termination counts the whole service and subtracts what was paid
		self.leaves(self.employees[2])
		termination = self.settlement(self.employees[2], settlement_date=MONTH.end, submit=False)
		self.assertEqual(termination.severance_paid, severance)
		self.assertNotIn("severance", self.amounts(termination))
		self.assertNotIn("eid", self.amounts(termination), "the Eid of the year is paid")


class TestGroupReport(SettlementCase):
	def test_headcount_and_cost_per_person_and_month(self):
		month, _posting = self.posted()
		filters = {"company": COMPANY, "from_date": MONTH.start, "to_date": MONTH.end}
		_columns, rows, *_rest = group_headcount_and_cost.execute({**filters, "by_education": 0})
		self.assertEqual(sum(row["average_number"] for row in rows), 4)
		records = frappe.get_all(
			"Payroll Calculation Record", {"payroll_month": month.name, "status": "Active"}, pluck="name"
		)
		base = sum(
			frappe.get_all(
				"Payroll Calculation Line", {"parent": ("in", records), "rule": "base"}, pluck="amount"
			)
		)
		self.assertEqual(sum(row["base"] * row["average_number"] for row in rows), base)


class TestProvision(SettlementCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("Payroll Company Settings", COMPANY, "eid_provision", "Monthly")

	def provision(self, day, kind="Eid"):
		doc = frappe.get_doc(
			{"doctype": "Payroll Provision", "company": COMPANY, "kind": kind, "provision_date": day}
		).insert()
		self.assertFalse(doc.problems, [row.message for row in doc.problems])
		return doc.submit()

	def test_the_provision_account_equals_the_liability(self):
		self.posted()
		fx.make_employee(COMPANY, 90, joined=MONTH.start, hire=False)  # an employee without a contract
		first = self.provision(MONTH.end)
		self.assertEqual(first.number_of_people, 4, "only people with a contract on the day")
		self.assertEqual(
			[row.liability for row in first.rows], [CAPPED_EID_OF_A_MONTH] * 2 + [EID_OF_A_MONTH] * 2
		)
		self.post("payroll_provision", first.name)
		self.assertEqual(self.balance(self.accounts.provision), first.total_liability)

		# somebody leaves; the settlement takes the Eid from the provision
		person = self.employees[2]
		self.leaves(person)
		doc = self.settlement(person)
		self.post("employee_settlement", doc.name)
		self.assertEqual(doc.reload().eid_provision_used, EID_OF_A_MONTH)
		self.assertEqual(case.eid_paid(person, MONTH.end), EID_OF_A_MONTH)
		self.assertEqual(
			case.eid_paid(person, add_days(MONTH.end, -1)), 0, "a later settlement is not paid yet"
		)
		self.assertEqual(self.balance(self.accounts.provision), first.total_liability - EID_OF_A_MONTH)

		second = self.provision(MONTH.after(1).end)
		rows = {row.employee: row for row in second.rows}
		self.assertNotIn(person, rows, "nothing is owed to the leaver and nothing is left provided")
		self.assertEqual(rows[self.employees[0]].liability, to_rial(Fraction(90 * fx.DAILY_WAGE * 2, 12)))
		self.post("payroll_provision", second.name)
		self.assertEqual(self.balance(self.accounts.provision), second.total_liability)

	def test_a_provision_needs_its_setting_and_date(self):
		with self.assertRaises(frappe.ValidationError):
			self.provision(MONTH.end, kind="Severance")
		with self.assertRaises(frappe.ValidationError):
			self.provision(MONTH.start)
