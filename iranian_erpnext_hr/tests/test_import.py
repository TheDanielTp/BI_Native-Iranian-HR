"""The import of employees, contracts and orders from one workbook."""

from io import BytesIO

import frappe
from frappe.utils import getdate
from openpyxl import Workbook, load_workbook
from rahparvaz.party_identity.checks import make_national_code

from iranian_erpnext_hr.personnel import approval, terms, workbook
from iranian_erpnext_hr.personnel.importer import Importer
from iranian_erpnext_hr.tests.fixtures import made_up_iban, make_component, make_user
from iranian_erpnext_hr.tests.test_orders import OrderTestCase
from iranian_erpnext_hr.tests.test_personnel import COMPANY, START


def content(book):
	stream = BytesIO()
	book.save(stream)
	return stream.getvalue()


class TestPersonnelImport(OrderTestCase):
	def rows(self):
		"""Two people, written as a user would: Persian words, Jalali dates and Persian digits."""
		person = {
			"first_name": "_Test",
			"gender": "Male",
			"date_of_birth": "1370/05/06",
			"tax_status": "Main Employer",
		}
		contract = {
			"kind": "Full Time",
			"term": "Permanent",
			"from_date": "1470/01/01",
			"site": "Head Office",
		}
		hire = {"kind": "Hire", "effective_from": "1470/01/01"}
		return {
			"Employees": [
				{
					**person,
					"employee_number": "T-1",
					"last_name": "One",
					"date_of_joining": "۱۴۷۰/۰۱/۰۱",
					"ir_national_code": make_national_code("123456789"),
					"insurance_status": frappe._("Insured", "fa"),
				},
				{
					**person,
					"employee_number": "T-2",
					"last_name": "Two",
					"date_of_joining": START,
					"insurance_status": "Insured",
				},
			],
			"Family": [
				{
					"employee_number": "T-1",
					"relation": "Spouse",
					"person_name": "Spouse One",
					"from_date": "1470/01/01",
					"for_marriage": frappe._("Yes", "fa"),
				}
			],
			"Service in the Group": [
				{
					"employee_number": "T-2",
					"company_name": "Sister",
					"from_date": "1469/01/01",
					"to_date": "1469/06/31",
					"unpaid_days": "۳",
				}
			],
			"Contracts": [{"employee_number": number, **contract} for number in ("T-1", "T-2")],
			"Personnel Orders": [
				{"employee_number": "T-1", **hire, "wage": "۶٬۰۰۰٬۰۰۰"},
				{"employee_number": "T-2", **hire, "wage": 7000000.0},
			],
			"Pay Items": [
				{
					"employee_number": "T-2",
					"effective_from": "1470/01/01",
					**self.item("JOB", "Per Month", 1_000_000),
				}
			],
		}

	def book(self, *changes):
		"""``changes`` are (sheet, index of the row, field, value)."""
		rows = self.rows()
		for sheet, index, field, value in changes:
			rows[sheet][index][field] = value
		book = Workbook()
		book.remove(book.active)
		for sheet in workbook.SHEETS:
			page, columns = book.create_sheet(sheet.title), sheet.columns()
			page.append([label for _name, label, _field in columns])
			for row in rows.get(sheet.title, []):
				page.append([row.get(name) for name, _label, _field in columns])
		return content(book)

	def load(self, *changes):
		importer = Importer(COMPANY, workbook.read(self.book(*changes)))
		importer.run()
		return importer

	def test_everything_is_saved(self):
		importer = self.load()
		self.assertEqual(importer.problems, [])
		self.assertEqual(importer.counts(), {"Employee": 2, "Employment Contract": 2, "Personnel Order": 2})
		first, second = (
			frappe.get_doc("Employee", {"employee_number": number, "company": COMPANY})
			for number in ("T-1", "T-2")
		)
		self.assertEqual(getdate(first.date_of_joining), START)
		self.assertEqual(first.ir_dependants[0].person_name, "Spouse One")
		self.assertEqual(first.ir_insurance_periods[0].status, "Insured")
		service = second.ir_group_service[0]
		self.assertEqual((service.company_name, service.unpaid_days), ("Sister", 3))
		one, two = self.order_of(first.name), self.order_of(second.name)
		self.assertEqual((one.wage, two.wage), (6_000_000, 7_000_000))
		self.assertEqual(one.monthly_pay, 31 * 6_000_000 + 52_000_000 + 5_000_000)
		self.assertEqual(two.items[0].amount, 1_000_000)
		self.assertEqual(one.site, self.site)

	def test_every_mistake_is_listed_once(self):
		problems = self.load(
			("Employees", 0, "ir_national_code", "1234567890"), ("Contracts", 1, "kind", "Nonsense")
		).problems
		self.assertEqual(len(problems), 2, problems)
		self.assertTrue(any("Employees, row 2" in problem for problem in problems), problems)
		self.assertTrue(any("Contracts, row 3" in problem for problem in problems), problems)

	def test_wrong_cells(self):
		for change, message in (
			(("Personnel Orders", 0, "wage", "abc"), "not a number"),
			(("Personnel Orders", 0, "wage", 1), "below the minimum"),
			(("Contracts", 0, "from_date", "1470/13/01"), "not a date"),
			(("Contracts", 0, "site", "Nowhere"), "does not exist"),
			(("Family", 0, "for_marriage", "maybe"), "neither Yes nor No"),
			(("Employees", 1, "employee_number", "T-1"), "listed twice"),
			(("Personnel Orders", 0, "employee_number", "T-9"), "no employee with the number"),
			(("Pay Items", 0, "effective_from", "1470/02/01"), "no order in this file"),
		):
			with self.subTest(message):
				frappe.db.savepoint("wrong_cell")
				problems = self.load(change).problems
				frappe.db.rollback(save_point="wrong_cell")
				self.assertTrue(any(message in problem for problem in problems), problems)

	def document(self, *changes):
		doc = frappe.get_doc({"doctype": "Personnel Import", "company": COMPANY}).insert()
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"{frappe.generate_hash(length=8)}.xlsx",
				"content": self.book(*changes),
				"is_private": 1,
				"attached_to_doctype": doc.doctype,
				"attached_to_name": doc.name,
			}
		).insert()
		self.addCleanup(file.delete_file_from_filesystem)
		doc.file = file.file_url
		return doc.save()

	def test_the_document_checks_first_and_saves_nothing_with_errors(self):
		def outcome(doc, save):
			doc.run(save=save)
			doc.reload()
			filters = {"company": COMPANY, "employee_number": ("like", "T-%")}
			return doc.status, frappe.db.count("Employee", filters)

		wrong = self.document(("Personnel Orders", 0, "wage", 1))
		self.assertEqual(outcome(wrong, save=True), ("Has Errors", 0))
		self.assertIn("below the minimum", wrong.result)
		doc = self.document()
		self.assertEqual(outcome(doc, save=False), ("Checked", 0))
		self.assertEqual(outcome(doc, save=True), ("Imported", 2))
		with self.refused("Imported"):
			doc.start(save=True)

	def test_two_people_where_orders_need_two_steps(self):
		"""Design 15.12: one person prepares the file, another imports it."""
		frappe.get_doc("Payroll Company Settings", COMPANY).update(
			{"order_approval": approval.TWO_STEPS}
		).save()
		people = {"company": COMPANY, "employee_number": ("like", "T-%")}
		with self.set_user(make_user("import writer", "HR Manager", "Payroll Manager", company=COMPANY)):
			doc = self.document()
			doc.run(save=False)
			self.assertEqual(doc.reload().status, "Checked")
			doc.run(save=True)
			self.assertIn("Somebody else has to do this step", doc.reload().result)
			self.assertEqual(frappe.db.count("Employee", people), 0)
		with self.set_user(make_user("import approver", "HR Manager", "Payroll Manager", company=COMPANY)):
			frappe.get_doc(doc.doctype, doc.name).run(save=True)
		self.assertEqual((doc.reload().status, frappe.db.count("Employee", people)), ("Imported", 2))

	def test_rights_of_the_user(self):
		number, sheba = {"employee_number": "T-1", "company": COMPANY}, made_up_iban(3)
		with self.set_user(make_user("importing hr", "HR Manager", company=COMPANY)):
			self.assertEqual(self.load().problems, [])
			problems = self.load(("Employees", 0, "iban", sheba)).problems
		self.assertIn("You may not enter", problems[0])
		# payroll adds the bank accounts to people who exist
		book = Workbook()
		book.active.title = "Employees"
		book.active.append(["Employee Number", "IBAN"])
		book.active.append(["T-1", sheba])
		with self.set_user(make_user("importing payroll", "Payroll Manager", company=COMPANY)):
			importer = Importer(COMPANY, workbook.read(content(book)))
			importer.run()
		self.assertEqual(importer.problems, [])
		self.assertEqual(frappe.db.get_value("Employee", number, "iban"), sheba)
		self.assertIsNotNone(terms.order_on(frappe.db.get_value("Employee", number), START))

	def test_deduction_plans_and_opening_balances(self):
		kind = frappe.get_doc(
			{
				"doctype": "Payroll Deduction Type",
				"title": "Fund Loan",
				"company": COMPANY,
				"kind": "Loan",
				"deduction_item": make_component("_Test Fund Loan", "Deduction"),
			}
		).insert()
		book = Workbook()
		book.remove(book.active)
		rows = {
			"Employees": [
				["Employee Number", "First Name", "Gender", "Date of Birth", "Date of Joining"],
				["T-1", "_Test", "Male", "1370/05/06", START],
			],
			"Deduction Plans": [
				[
					"Employee Number",
					"Type of Deduction",
					"From Month",
					"Amount of a Month",
					"Total",
					"Repaid before This Plan",
					"Number of Instalments",
				],
				["T-1", "Fund Loan", "1470/01/01", "۲٬۰۰۰٬۰۰۰", 50_000_000, 10_000_000, None],
				["T-1", "Fund Loan", "1470/02/01", None, 100_000_000, None, 3],
			],
			"Opening Balances": [
				[
					"Employee Number",
					"First Month Calculated Here",
					"Tax Months",
					"Taxable Pay",
					"Tax Withheld",
				],
				["T-1", "1470/03/01", 2, 400_000_000, 1_000_000],
			],
		}
		for title, lines in rows.items():
			page = book.create_sheet(title)
			for line in lines:
				page.append(line)
		with self.set_user(make_user("importing hr only", "HR Manager", company=COMPANY)):
			importer = Importer(COMPANY, workbook.read(content(book)))
			importer.run()
		# HR has no right to them; the person's later rows only repeat the problem
		self.assertEqual(len(importer.problems), 1, importer.problems)
		self.assertIn("Deduction Plans, row 2", importer.problems[0])
		with self.set_user(make_user("importing payroll only", "Payroll Manager", company=COMPANY)):
			importer = Importer(COMPANY, workbook.read(content(book)))
			importer.run()
		self.assertEqual(importer.problems, [])
		employee = frappe.db.get_value("Employee", {"employee_number": "T-1", "company": COMPANY})
		plan = frappe.get_doc("Payroll Deduction Plan", {"employee": employee, "total": 50_000_000})
		self.assertEqual(
			(plan.deduction_type, plan.amount, plan.total, plan.docstatus),
			(kind.name, 2_000_000, 50_000_000, 1),
		)
		plan = frappe.get_doc("Payroll Deduction Plan", {"employee": employee, "total": 100_000_000})
		self.assertEqual((plan.instalments, plan.amount, plan.remainder), (3, 33_333_333, 1))
		opening = frappe.get_doc("Payroll Opening Balance", {"employee": employee})
		self.assertEqual((opening.tax_months, opening.taxable, opening.docstatus), (2, 400_000_000, 1))

	def test_the_template_can_be_read_again(self):
		for language in ("en", "fa"):
			with self.subTest(language):
				previous, frappe.local.lang = frappe.local.lang, language
				try:
					template = workbook.template()
				finally:
					frappe.local.lang = previous
				self.assertEqual(len(load_workbook(BytesIO(template)).worksheets), len(workbook.SHEETS))
				with self.refused("no rows"):
					workbook.read(template)
