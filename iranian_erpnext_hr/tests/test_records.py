"""What reports and payslips show: the stored calculation, to the rial, and only to those who may see it."""

import frappe
from frappe.desk.query_report import run as run_report
from frappe.www.printview import get_rendered_template

from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.tests import fixtures as fx
from iranian_erpnext_hr.tests.test_month import MonthTestCase

COMPANY = "_Test Payroll Reports"
FIRST, SECOND = PayrollMonth(1470, 1), PayrollMonth(1470, 2)


class TestReports(MonthTestCase):
	COMPANY, ABBR = COMPANY, "_TPR"

	def setUp(self):
		super().setUp()
		self.saver, self.leaver = self.hired("saver"), self.hired("leaver")
		self.kind = fx.make_deduction_type(COMPANY, "Savings", "Savings or Insurance", employer=True)
		self.loans = fx.make_deduction_type(COMPANY, "Loan", "Loan")
		fx.make_plan(
			self.saver, self.kind, FIRST.start, amount=1_000_000, employer_rule="Same as the Employee"
		)
		fx.make_plan(self.saver, self.loans, FIRST.start, amount=300_000_000, total=500_000_000)
		self.first = fx.run_month(COMPANY, FIRST)

	def report(self, name, month, **filters):
		found = run_report(
			name, filters={"payroll_month": month.name, **filters}, ignore_prepared_report=True
		)
		return found["columns"], [row for row in found["result"] if isinstance(row, dict)]

	def test_register(self):
		columns, rows = self.report("Payroll Register", self.first)
		self.assertEqual(len(rows), 2)
		labels = {column["fieldname"]: column["label"] for column in columns}
		for record in (fx.record_of(self.first, person) for person in (self.saver, self.leaver)):
			row = next(row for row in rows if row["employee"] == record.employee)
			items = {labels[field]: value for field, value in row.items() if field.startswith("item_")}
			self.assertEqual(
				items,
				{
					line.salary_component: line.amount
					for line in record.lines
					if line.side in ("Earning", "Deduction", "Employer")
				},
			)
			self.assertEqual((row["net_pay"], row["days"]), (record.net_pay, 31))
			self.assertEqual(
				row["employee_name"], frappe.db.get_value("Employee", row["employee"], "employee_name")
			)
		self.assertEqual(sum(row["net_pay"] for row in rows), self.first.total_net)
		self.assertEqual(
			{fx.record_of(self.first, person).company for person in (self.saver, self.leaver)}, {COMPANY}
		)
		self.assertEqual(
			self.report("Payroll Register", self.first, site=fx.make_site(COMPANY, "Other"))[1], []
		)

	def test_variance(self):
		fx.make_order(self.leaver, "End", last_day=FIRST.end)
		joined = fx.make_employee(COMPANY, "joiner", joined=SECOND.start)
		second = fx.run_month(COMPANY, SECOND, work={self.saver: {"overtime": "40:00"}}, until="Calculated")
		rows = {row["employee"]: row for row in self.report("Payroll Variance", second, limit=10)[1]}
		self.assertIn("No longer paid", rows[self.leaver]["remarks"])
		self.assertEqual(rows[self.leaver]["now"], 0)
		self.assertIn("New in this month", rows[joined]["remarks"])
		self.assertIn(fx.item("OVERTIME"), rows[self.saver]["remarks"])
		# 221,340,000 - 1,000,000 fit in the first month, and the rest of the loan is taken with the second
		self.assertEqual(rows[self.saver]["before"], self.net(self.first, self.saver))
		self.assertEqual(rows[self.saver]["now"], self.net(second, self.saver))
		only = self.report("Payroll Variance", self.first, limit=10)[1]
		self.assertEqual([row["employee"] for row in only], [self.saver], "carried and nothing paid")
		self.assertIn("Nothing is paid", only[0]["remarks"])

	def test_deductions(self):
		rows = {row["item"]: row for row in self.report("Payroll Deductions", self.first)[1]}
		loan, savings = rows["_Test Loan"], rows["_Test Savings"]
		self.assertEqual((loan["deducted"], loan["carried"]), (221_340_000, 78_660_000))
		self.assertEqual(loan["balance"], 500_000_000 - 221_340_000)
		self.assertEqual(
			(savings.get("deducted"), savings["employer_share"], savings["carried"]),
			(None, 1_000_000, 1_000_000),
		)
		only = self.report("Payroll Deductions", self.first, deduction_type=self.loans)[1]
		self.assertEqual([row["item"] for row in only], ["_Test Loan"])

	def test_who_sees_a_report(self):
		for name, roles, company, number in (
			("report manager", ["Payroll Manager"], COMPANY, 2),
			("report stranger", ["Payroll Manager"], None, None),
			("report hr", ["HR Manager"], COMPANY, None),
		):
			user = fx.make_user(name, *roles, company=company)
			with self.subTest(name), self.set_user(user):
				if number:
					self.assertEqual(len(self.report("Payroll Register", self.first)[1]), number)
				else:
					with self.assertRaises(frappe.PermissionError):
						self.report("Payroll Register", self.first)

	def test_payslip(self):
		second = fx.run_month(COMPANY, SECOND)
		slip = fx.slip_of(second, self.saver)
		previous, frappe.local.lang = frappe.local.lang, "fa"
		try:
			html = get_rendered_template(
				slip, print_format=frappe.get_doc("Print Format", "Payslip Persian"), meta=slip.meta
			)
		finally:
			frappe.local.lang = previous
		for expected in ("اردیبهشت ۱۴۷۰", "۱۶,۶۶۰,۰۰۰", "فیش حقوقی"):
			self.assertIn(expected, html)
		# 500,000,000 less twice 221,340,000
		self.assertIn("۵۷,۳۲۰,۰۰۰", html)
		self.assertNotIn("None", html)
