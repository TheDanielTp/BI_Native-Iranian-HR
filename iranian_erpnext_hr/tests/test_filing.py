"""The insurance and tax lists of a posted month (design 10): they equal the records, they file the month, and a
remittance marks them paid."""

import frappe
from frappe.utils import add_days

from iranian_erpnext_hr.filing import insurance, state
from iranian_erpnext_hr.iranian_erpnext_hr.report.statutory_check import statutory_check
from iranian_erpnext_hr.tests import fixtures as fx
from iranian_erpnext_hr.tests.test_posting import COMPANY, INSURANCE_RULES, MONTH, PostingCase

IDENTITY = {
	"ir_national_code": "0012345679",
	"ir_father_name": "_Test Father",
	"ir_insurance_number": "123456",
	"ir_sso_job_title": "_Test Job",
	"ir_sso_job_code": "_T1234",
	"last_name": "_Test Family",
}


class TestFiling(PostingCase):
	def setUp(self):
		super().setUp()
		self.workshop = frappe.get_cached_value("Payroll Site", self.head, "workshop")

	def identify(self, *employees):
		for number, employee in enumerate(employees or self.employees):
			frappe.db.set_value("Employee", employee, {**IDENTITY, "ir_insurance_number": f"12345{number}"})

	def insurance_list(self, submit=True, **values):
		doc = frappe.get_doc(
			{
				"doctype": "Insurance List",
				"company": COMPANY,
				"payroll_month": self.month.name,
				"workshop": self.workshop,
				**values,
			}
		).insert()
		return doc.submit() if submit else doc

	def tax_list(self, submit=True, **values):
		doc = frappe.get_doc(
			{"doctype": "Salary Tax List", "company": COMPANY, "payroll_month": self.month.name, **values}
		).insert()
		return doc.submit() if submit else doc

	def post(self):
		self.month, self.posting = self.posted()
		return self.month

	def test_the_lists_equal_the_records(self):
		self.post()
		self.identify()
		insurance = self.insurance_list()
		self.assertEqual(insurance.status, "Checked")
		self.assertEqual(insurance.number_of_people, 4)
		lines = self.lines(rules=INSURANCE_RULES)
		for rule, field in zip(
			INSURANCE_RULES, ("employee_share", "employer_share", "unemployment_share"), strict=True
		):
			self.assertEqual(insurance.get(field), sum(line.amount for line in lines if line.rule == rule))
		self.assertEqual(insurance.total_days, 4 * MONTH.days)
		for row in insurance.rows:
			self.assertEqual(row.monthly_wage + row.benefits, row.insurable)
			self.assertEqual(row.start_date, MONTH.start)
			self.assertTrue(row.daily_wage)
			self.assertEqual(
				row.employee_name, frappe.db.get_value("Employee", row.employee, "employee_name")
			)
		self.assertEqual(
			(insurance.employee_rate, insurance.employer_rate, insurance.unemployment_rate), (7, 20, 3)
		)

		tax = self.tax_list()
		self.assertEqual(tax.number_of_people, 4)
		self.assertTrue(tax.total_tax)
		self.assertEqual(tax.total_tax, sum(line.amount for line in self.lines(rules=("tax",))))
		earnings = sum(line.amount for line in self.lines(side=("Earning",)))
		self.assertEqual(tax.total_pay, earnings)
		self.assertEqual(tax.total_pay, tax.total_exempt + tax.total_deducted + tax.total_taxable)

	def test_missing_identity_is_named(self):
		self.post()
		doc = self.insurance_list(submit=False)
		self.assertEqual(len(doc.problems), 4)
		self.assertIn("National Code", doc.problems[0].message)
		with self.assertRaises(frappe.ValidationError):
			doc.submit()
		self.identify()
		doc.reload()
		doc.save()
		self.assertFalse(doc.problems)
		doc.submit()

	def test_overdue_kinds(self):
		"""Design 15.4, P2: a supplementary list is overdue to this Jalali year or to an earlier one; a main list is not."""
		self.assertIsNone(insurance.overdue_kind("Main", 1404, "2026-12-15"))
		self.assertEqual(
			insurance.overdue_kind("Supplementary", 1405, "2026-12-15"), insurance.OVERDUE_THIS_YEAR
		)
		self.assertEqual(
			insurance.overdue_kind("Supplementary", 1404, "2026-12-15"), insurance.OVERDUE_EARLIER
		)
		self.assertEqual(
			insurance.overdue_kind("Supplementary", 1404, "2025-03-20"), insurance.OVERDUE_THIS_YEAR
		)

	def test_the_job_code_of_the_designation(self):
		"""Design 15.4, P3: a person without an insurance job code of their own is listed with their designation's."""
		self.post()
		self.identify()
		if not frappe.db.exists("Designation", "_Test Welder"):
			frappe.get_doc({"doctype": "Designation", "designation_name": "_Test Welder"}).insert()
		frappe.db.set_value("Designation", "_Test Welder", "ir_sso_job_code", "_T7777")
		frappe.db.set_value(
			"Employee", self.employees[0], {"ir_sso_job_code": None, "designation": "_Test Welder"}
		)
		frappe.db.set_value("Employee", self.employees[1], {"ir_sso_job_code": None, "designation": None})
		doc = self.insurance_list(submit=False)
		codes = {row.employee: row.job_code for row in doc.rows}
		self.assertEqual(codes[self.employees[0]], "_T7777")
		self.assertEqual(codes[self.employees[2]], "_T1234")
		self.assertEqual(len(doc.problems), 1)
		self.assertIn("Job Code", doc.problems[0].message)

	def test_a_pay_item_without_a_column_is_named(self):
		self.post()
		self.identify()
		policy = frappe.db.get_value(
			"Payroll Calculation Record", {"payroll_month": self.month.name}, "policy"
		)
		row = frappe.db.get_value(
			"Payroll Policy Item",
			{"parent": policy, "rule": "Base Wage"},
			["name", "salary_component"],
			as_dict=True,
		)
		frappe.db.set_value("Payroll Policy Item", row.name, {"insurance_column": None, "tax_column": None})
		for doc in (self.insurance_list(submit=False), self.tax_list(submit=False)):
			self.assertEqual(len(doc.problems), 1)
			self.assertIn(row.salary_component, doc.problems[0].message)

	def test_accepted_lists_file_the_month(self):
		self.post()
		self.identify()
		insurance = self.insurance_list()
		with self.assertRaises(frappe.ValidationError):
			self.insurance_list(), "a second main list"
		with self.assertRaises(frappe.ValidationError):
			self.posting.cancel()
		self.assertFalse(insurance.accept("2026-01-01", "SSO-1"))
		self.assertEqual(self.month.reload().status, "Posted")
		self.assertEqual(
			state.missing(self.month.name), ["The tax list without a workshop ID is not accepted."]
		)
		tax = self.tax_list()
		# a list that is not accepted can be cancelled and made again
		tax.cancel()
		tax = self.tax_list()
		self.assertTrue(tax.accept("2026-01-01", "TAX-1"))
		self.assertEqual(self.month.reload().status, "Filed")
		_columns, rows, *_rest = statutory_check.execute({"company": COMPANY})
		row = next(row for row in rows if row["payroll_month"] == self.month.name)
		self.assertEqual((row["insurance_difference"], row["tax_difference"], row["posted"]), (0, 0, 1))
		self.assertEqual(row["insurance_lists"], insurance.total_contributions)
		self.assertEqual(row["lists_accepted"], "2 / 2")
		insurance.reload()
		with self.assertRaises(frappe.ValidationError):
			insurance.cancel()
		fx.step(self.month, "close")
		self.assertEqual(self.month.reload().status, "Closed")

	def test_each_contract_row_has_its_own_list(self):
		row = frappe.get_doc(
			{
				"doctype": "Insurance Contract Row",
				"workshop": self.workshop,
				"row_number": "1",
				"contract_number": "C-1",
				"from_date": MONTH.start,
				"commission_rate": 5,
			}
		).insert()
		frappe.db.set_value("Payroll Site", self.other, "contract_row", row.name)
		self.post()
		self.identify()
		self.assertEqual(state.needed(self.month.name)[0], {(self.workshop, None), (self.workshop, row.name)})
		main = self.insurance_list()
		contract = self.insurance_list(contract_row=row.name)
		self.assertEqual((main.number_of_people, contract.number_of_people), (3, 1))
		self.assertEqual((main.commission_rate, contract.commission_rate), (0, 5))  # design 15.4, P2
		self.assertEqual(contract.rows[0].employee, self.employees[3])
		self.assertEqual(
			main.total_contributions + contract.total_contributions,
			sum(line.amount for line in self.lines(rules=INSURANCE_RULES)),
		)
		main.accept("2026-01-01", "SSO-1")
		self.tax_list().accept("2026-01-01", "TAX-1")
		self.assertEqual(self.month.reload().status, "Posted", "the contract row's list is missing")
		contract.accept("2026-01-01", "SSO-2")
		self.assertEqual(self.month.reload().status, "Filed")

	def test_a_remittance_marks_the_list_paid(self):
		self.post()
		self.identify()
		insurance = self.insurance_list()
		insurance.accept("2026-01-01", "SSO-1")
		remittance = self.remittance("Social Security", workshop=self.workshop)
		self.assertEqual(insurance.reload().status, "Paid")
		remittance.cancel()
		self.assertEqual(insurance.reload().status, "Accepted")

	def test_supplementary_lists_add_what_came_later(self):
		fx.make_policy(
			COMPANY,
			MONTH.start,
			difference_insured_in="The Month They Belong To",
			difference_taxed_in="The Month They Belong To",
		)
		fx.make_parameter_set("Wage", MONTH.start, housing=9_000_000)
		self.post()
		self.identify()
		self.insurance_list().accept("2026-01-01", "SSO-1")
		self.tax_list().accept("2026-01-01", "TAX-1")
		fx.step(self.month, "close")
		# the housing allowance is raised for the month after it was closed
		fx.make_parameter_set("Wage", MONTH.start, housing=30_000_000, issued_on=add_days(MONTH.start, 40))
		second = fx.open_month(COMPANY, MONTH.after(1))
		recalculation = frappe.get_doc(
			{
				"doctype": "Payroll Recalculation",
				"company": COMPANY,
				"reason": "Test",
				"payment_month": second.name,
				"months": [{"payroll_month": self.month.name}],
				"recovery_months": 1,
			}
		).insert()
		self.assertFalse(recalculation.calculate())
		recalculation.reload().submit()
		fx.attend(second)
		fx.go_on(second)

		later = frappe.db.sql(
			"""select line.rule, sum(line.amount) amount from `tabPayroll Calculation Line` line
			join `tabPayroll Calculation Record` record on record.name = line.parent
			where record.payroll_month = %s and record.status = 'Active' and line.belongs_to = %s group by line.rule""",
			(second.name, str(MONTH)),
			as_dict=True,
		)
		later = {row.rule: int(row.amount) for row in later}
		self.assertTrue(later.get("insurance_employee") and later.get("tax"))
		supplementary = self.insurance_list(kind="Supplementary")
		self.assertEqual((supplementary.list_number, supplementary.number_of_people), (1, 4))
		self.assertEqual(supplementary.overdue_kind, insurance.OVERDUE_THIS_YEAR)  # design 15.4, P2
		self.assertEqual(supplementary.employee_share, later["insurance_employee"])
		self.assertEqual(supplementary.total_days, 0)
		correction = self.tax_list(kind="Correction")
		self.assertEqual(correction.total_tax, later["tax"])
		# what is listed is not listed again
		again = self.insurance_list(kind="Supplementary", submit=False)
		self.assertEqual(again.number_of_people, 0)
		self.assertTrue(again.problems)
		self.assertEqual(self.month.reload().status, "Closed")
