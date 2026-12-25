"""Who can see and change pay. Every check runs as a real user."""

import frappe
from rahparvaz.tests.fixtures import make_jalali_year

from iranian_erpnext_hr.iranian_erpnext_hr.doctype.payroll_calculation_record.payroll_calculation_record import (
	explain,
)
from iranian_erpnext_hr.payroll import run
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.setup import permissions
from iranian_erpnext_hr.tests import fixtures as fx
from iranian_erpnext_hr.tests.fixtures import made_up_iban, make_user

COMPANY, OTHER = "_Test Iranian Pay Access", "_Test Other Pay Access"
MONTH = PayrollMonth(1470, 2)
IBAN, OTHER_IBAN = made_up_iban(1), made_up_iban(2)
PAY_DOCTYPES = ("Salary Slip", "Payroll Entry", "Salary Structure Assignment", "Additional Salary")


class TestPayAccess(fx.PayrollTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for company, abbr in ((COMPANY, "_TIPA"), (OTHER, "_TOPA")):
			fx.make_payroll_company(company, abbr)
		make_jalali_year("_Test Access 1470", 1470, [COMPANY, OTHER])
		cls.worker_user = make_user("worker", "Employee")
		cls.colleague_user = make_user("colleague", "Employee")
		cls.worker = fx.make_employee(COMPANY, "worker", user=cls.worker_user)
		cls.colleague = fx.make_employee(COMPANY, "colleague", user=cls.colleague_user)
		cls.stranger = fx.make_employee(OTHER, "stranger")
		frappe.db.set_value("Employee", cls.worker, {"iban": IBAN, "ctc": 999})
		cls.slips = {}
		for company in (COMPANY, OTHER):
			fx.run_month(company, MONTH, until="Calculated")
			for slip in frappe.get_all("Salary Slip", {"company": company}, ["name", "employee"]):
				cls.slips[slip.employee] = slip.name

	def visible(self, user, doctype="Salary Slip", **kwargs):
		with self.set_user(user):
			return frappe.get_list(doctype, pluck="name", limit=0, **kwargs)

	def test_hr_roles_do_not_see_pay(self):
		user = make_user("hr", "HR User", "HR Manager", company=COMPANY)
		with self.set_user(user):
			for doctype in (*PAY_DOCTYPES, "Salary Structure"):
				for right in ("read", "write", "create", "submit", "report"):
					self.assertFalse(frappe.has_permission(doctype, right), (doctype, right))

	def test_no_hrms_pay_report_is_open(self):
		"""They read slips without permissions, so a payroll role would see other companies too."""
		user = make_user(
			"reports", "HR User", "HR Manager", "Employee", "Payroll Manager", "Auditor", company=COMPANY
		)
		reports = frappe.get_all("Report", {"module": "Payroll", "disabled": 0}, ["name", "ref_doctype"])
		self.assertTrue(reports)
		with self.set_user(user):
			is_open = [
				report.name
				for report in reports
				if frappe.get_doc("Report", report.name).is_permitted()
				and frappe.has_permission(report.ref_doctype, "report")
			]
		self.assertEqual(is_open, [])

	def test_payroll_role_sees_only_its_companies(self):
		user = make_user("payroll", "Payroll User", company=COMPANY)
		self.assertCountEqual(self.visible(user), [self.slips[self.worker], self.slips[self.colleague]])
		with self.set_user(user):
			self.assertFalse(frappe.get_doc("Salary Slip", self.slips[self.stranger]).has_permission("read"))
			self.assertFalse(frappe.has_permission("Salary Slip", "submit"))
			self.assertFalse(frappe.has_permission("Payroll Entry", "cancel"))

	def test_payroll_role_without_a_company_sees_nothing(self):
		user = make_user("payroll nowhere", "Payroll Manager")
		for doctype in PAY_DOCTYPES:
			self.assertEqual(self.visible(user, doctype), [], doctype)
		with self.set_user(user):
			self.assertFalse(frappe.get_doc("Salary Slip", self.slips[self.worker]).has_permission("read"))

	def test_payroll_user_calculates_and_manager_approves(self):
		user = make_user("calculates", "Payroll User", company=COMPANY)
		manager = make_user("approves", "Payroll Manager", company=COMPANY)
		month = frappe.get_doc("Payroll Month", {"company": COMPANY})
		fx.step(month, "send_back", reason="Test")
		with self.set_user(user):
			fx.step(month, "approve_inputs")
			fx.step(month, "calculate", everybody=True)
			with self.assertRaises(frappe.PermissionError):
				run.start(month.name, "approve")
		with self.set_user(manager):
			fx.step(month, "approve")
			posting = frappe.get_doc("Payroll Posting", {"company": COMPANY})
			self.assertEqual((month.status, posting.number_of_slips), ("Approved", 2))
			self.assertTrue(posting.has_permission("read"))
			self.assertFalse(posting.has_permission("write"))
			self.assertFalse(posting.has_permission("submit"))

	def test_hr_enters_work_and_does_not_see_pay(self):
		"""HR picks the month, but the month and everything calculated stay closed."""
		month = frappe.get_doc("Payroll Month", {"company": COMPANY})
		fx.step(month, "send_back", reason="Test")
		frappe.get_doc("Monthly Work Summary", {"payroll_month": month.name}).cancel()
		with self.set_user(make_user("work hr", "HR User", company=COMPANY)):
			self.assertTrue(frappe.get_doc("Payroll Month", month.name).has_permission("select"))
			self.assertFalse(frappe.get_doc("Payroll Month", month.name).has_permission("read"))
			fx.attend(month)
			for doctype in (
				"Payroll Item Batch",
				"Payroll Deduction Plan",
				"Payroll Calculation Record",
				"Payroll Recalculation",
				"Payroll Opening Balance",
			):
				self.assertFalse(frappe.has_permission(doctype, "read"), doctype)

	def test_records_are_read_by_payroll_only_and_written_by_nobody(self):
		user = make_user("records", "Payroll Manager", company=COMPANY)
		found = self.visible(user, "Payroll Calculation Record")
		self.assertEqual(len(found), 2)
		with self.set_user(user):
			doc = frappe.get_doc("Payroll Calculation Record", found[0])
			self.assertFalse(doc.has_permission("write") or doc.has_permission("delete"))
		self.assertEqual(
			self.visible(make_user("no records", "Payroll Manager"), "Payroll Calculation Record"), []
		)
		with self.set_user(self.worker_user):
			self.assertFalse(frappe.has_permission("Payroll Calculation Record", "read"))
			with self.assertRaises(frappe.PermissionError):
				explain(self.slips[self.colleague])

	def test_payroll_roles_can_fill_in_the_form(self):
		"""The form asks for more than saving does: the defaults of the company and the records to pick from."""
		account = frappe.db.get_value("Account", {"company": COMPANY, "is_group": 0})
		other_account = frappe.db.get_value("Account", {"company": OTHER, "is_group": 0})
		links = [field.options for field in frappe.get_meta("Payroll Entry").get_link_fields()]
		for role in ("Payroll User", "Payroll Manager"):
			with self.set_user(make_user(f"form {role}", role, company=COMPANY)):
				defaults = frappe.call(
					"frappe.client.get_value",
					doctype="Company",
					filters={"name": COMPANY},
					fieldname="default_currency",
				)
				self.assertTrue(defaults["default_currency"])
				# a bank account is only for the bank entry of HRMS, which Iranian payroll refuses
				for doctype in set(links) - {"Bank Account"}:
					self.assertTrue(
						frappe.has_permission(doctype, "select") or frappe.has_permission(doctype, "read"),
						(role, doctype),
					)
				self.assertTrue(frappe.get_doc("Account", account).has_permission("select"))
				self.assertFalse(frappe.get_doc("Account", other_account).has_permission("select"))
				for doctype in ("Account", "Company", "Cost Center"):
					self.assertFalse(frappe.has_permission(doctype, "write"), (role, doctype))
				self.assertFalse(frappe.has_permission("GL Entry", "read"), role)

	def test_employee_sees_only_own_submitted_slip(self):
		own = self.slips[self.worker]
		self.assertEqual(self.visible(self.worker_user), [])
		with self.set_user(self.worker_user):
			self.assertFalse(frappe.get_doc("Salary Slip", own).has_permission("read"))
		for name in self.slips.values():
			frappe.db.set_value("Salary Slip", name, "docstatus", 1)
		self.assertEqual(self.visible(self.worker_user), [own])
		with self.set_user(self.worker_user):
			self.assertTrue(frappe.get_doc("Salary Slip", own).has_permission("read"))
			self.assertFalse(frappe.get_doc("Salary Slip", own).has_permission("write"))
			self.assertFalse(frappe.get_doc("Salary Slip", self.slips[self.colleague]).has_permission("read"))

	def test_employee_sees_only_own_record(self):
		self.assertEqual(self.visible(self.worker_user, "Employee"), [self.worker])
		with self.set_user(self.worker_user):
			self.assertFalse(frappe.get_doc("Employee", self.colleague).has_permission("read"))
			self.assertFalse(frappe.get_doc("Employee", self.worker).has_permission("write"))

	def test_accounting_still_finds_employees(self):
		"""Employee is a party in vouchers: accounting roles only select it, and must keep that."""
		user = make_user("accounts", "Accounts User", "Employee")
		with self.set_user(user):
			self.assertTrue(frappe.get_doc("Employee", self.colleague).has_permission("select"))
			found = frappe.call("frappe.desk.search.search_link", doctype="Employee", txt="_Test Worker")
		self.assertIn(self.colleague, [row["value"] for row in found])

	def test_hr_user_neither_sees_nor_changes_pay_fields(self):
		user = make_user("hr fields", "HR User", company=COMPANY)
		with self.set_user(user):
			employee = frappe.get_doc("Employee", self.worker)
			employee.iban, employee.middle_name = OTHER_IBAN, "changed"
			employee.save()
			employee = frappe.get_doc("Employee", self.worker)
			employee.apply_fieldlevel_read_permissions()
			self.assertFalse(employee.get("iban"))
			self.assertFalse(employee.get("ctc"))
			row = frappe.get_list("Employee", {"name": self.worker}, ["name", "iban", "ctc"])[0]
			self.assertFalse(row.get("iban") or row.get("ctc"))
		self.assertEqual(
			frappe.db.get_value("Employee", self.worker, ["iban", "middle_name"]),
			(IBAN, "changed"),
		)

	def test_payroll_manager_changes_pay_fields(self):
		user = make_user("pay fields", "Payroll Manager", company=COMPANY)
		with self.set_user(user):
			employee = frappe.get_doc("Employee", self.worker)
			employee.bank_ac_no = "123"
			employee.save()
		self.assertEqual(frappe.db.get_value("Employee", self.worker, "bank_ac_no"), "123")

	def test_a_site_may_let_self_service_write_employee(self):
		"""Design 15.9, R12: the site setting gives the write back, and a migration keeps it."""
		settings = frappe.get_single("Iranian HR Settings")
		settings.self_service_edits_employee = 1
		settings.save()
		self.addCleanup(
			lambda: frappe.get_single("Iranian HR Settings").update({"self_service_edits_employee": 0}).save()
		)
		permissions.protect_self_service()  # as a migration does
		user_type = frappe.get_doc("User Type", permissions.SELF_SERVICE)
		self.assertEqual(
			[row.write for row in user_type.user_doctypes if row.document_type == "Employee"], [1]
		)

	def test_self_service_never_writes_employee(self):
		"""Also after HRMS sets its user type up again."""
		from hrms.setup import add_non_standard_user_types

		add_non_standard_user_types()
		permissions.protect_self_service()
		rows = frappe.get_all(
			"Custom DocPerm", {"parent": "Employee", "role": permissions.SELF_SERVICE}, ["write"]
		)
		self.assertTrue(rows)
		self.assertFalse(any(row.write for row in rows))
		user_type = frappe.get_doc("User Type", permissions.SELF_SERVICE)
		self.assertEqual(
			[row.write for row in user_type.user_doctypes if row.document_type == "Employee"], [0]
		)
