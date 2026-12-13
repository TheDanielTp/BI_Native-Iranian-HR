"""The salary slips and the Payroll Entry of a month: made, submitted and removed by the month only."""

from dataclasses import replace
from unittest.mock import patch

import frappe
from hrms.payroll.doctype.payroll_entry.payroll_entry import PayrollEntry
from rahparvaz.tests.fixtures import make_jalali_year

from iranian_erpnext_hr.hrms_adapter import guards, slips
from iranian_erpnext_hr.payroll import calculation, locks, run
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.posting import draft
from iranian_erpnext_hr.tests import fixtures as fx

COMPANY, OTHER = "_Test Iranian Payroll Entry", "_Test HRMS Payroll Entry"
MONTH = PayrollMonth(1470, 2)


class TestPayrollEntry(fx.PayrollTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		fx.make_payroll_company(COMPANY, "_TIPE")
		fx.make_payroll_company(OTHER, "_THPE", enabled=False)
		make_jalali_year("_Test Entry 1470", 1470, [COMPANY, OTHER])
		cls.employees = [fx.make_employee(COMPANY, number) for number in range(3)]

	def entry(self, month):
		return frappe.get_doc("Payroll Entry", slips.entry_of(month))

	def slips(self, month, docstatus):
		return frappe.get_all(
			"Salary Slip",
			{"company": COMPANY, "start_date": month.start_date, "docstatus": docstatus},
			pluck="employee",
		)

	def assert_nothing_in_the_ledger(self):
		for doctype in ("Journal Entry", "GL Entry"):
			self.assertFalse(frappe.db.exists(doctype, {"company": COMPANY}), doctype)

	def test_employees_of_the_month(self):
		fx.make_employee(COMPANY, "left before", left=frappe.utils.add_days(MONTH.start, -1))
		fx.make_employee(COMPANY, "joins later", joined=frappe.utils.add_days(MONTH.end, 1))
		last_day = fx.make_employee(COMPANY, "joins on the last day", joined=MONTH.end)
		first_day = fx.make_employee(COMPANY, "leaves on the first day", left=MONTH.start)
		month = fx.run_month(COMPANY, MONTH, until="Calculated")
		people = [*self.employees, last_day, first_day]
		self.assertCountEqual(self.slips(month, 0), people)
		self.assertCountEqual([row.employee for row in self.entry(month).employees], people)

	def test_from_slips_to_a_draft_posting(self):
		with fx.use_trial_calculation():
			month = fx.run_month(COMPANY, MONTH, until="Calculated")
			entry = self.entry(month)
			self.assertFalse(draft.find(entry.name, 0))
			fx.approve(month)
		self.assertCountEqual(self.slips(month, 1), self.employees)
		entry.reload()
		self.assertEqual((entry.status, entry.salary_slips_submitted), ("Submitted", 1))
		posting = frappe.get_doc("Payroll Posting", draft.find(entry.name, 0))
		self.assertEqual((posting.number_of_slips, posting.posting_date), (3, MONTH.end))
		self.assertEqual(posting.total_net_pay, 3 * 186_671_535)
		self.assertEqual(posting.total_earnings - posting.total_deductions, posting.total_net_pay)
		self.assert_nothing_in_the_ledger()
		with self.assertRaises(frappe.ValidationError):
			posting.submit()

	def test_all_slips_are_submitted_or_none(self):
		"""One slip would change after it was checked."""
		with fx.use_trial_calculation():
			month = fx.run_month(COMPANY, MONTH, until="Calculated")
		late = self.employees[1]
		original = calculation.of_month

		def changed(employee, payroll_month):
			found = original(employee, payroll_month)
			return replace(found, result=fx.trial_result(31, fx.DAILY_WAGE + (employee == late)))

		with patch.object(calculation, "of_month", changed):
			fx.approve(month, ["changed after the salary slip was calculated"])
		self.assertEqual((month.status, month.problems[0].employee), ("Calculated", late))
		self.assertCountEqual(self.slips(month, 0), self.employees)
		self.assertEqual([fx.slip_of(month, person).ir_outdated for person in self.employees], [0, 1, 0])
		with fx.use_trial_calculation():
			fx.approve(month, ["Calculate again"])
			fx.step(month, "calculate")
			fx.approve(month)
		self.assertEqual(month.status, "Approved")

	def test_sending_back_removes_slips_and_draft(self):
		month = fx.run_month(COMPANY, MONTH)
		entry = self.entry(month)
		fx.step(month, "send_back", reason="A bonus is missing")
		self.assertEqual((month.status, month.number_of_slips), ("Inputs Approved", 0))
		self.assertFalse(frappe.db.exists("Salary Slip", {"payroll_entry": entry.name}))
		self.assertFalse(frappe.db.exists("Payroll Posting", {"payroll_entry": entry.name}))
		self.assertFalse(frappe.flags.payroll_month_action)
		self.assert_nothing_in_the_ledger()
		fx.step(month, "calculate")
		self.assertEqual(len(self.slips(month, 0)), 3)

	def test_a_posted_payroll_is_not_sent_back(self):
		month = fx.run_month(COMPANY, MONTH)
		frappe.db.set_value("Payroll Posting", draft.find(self.entry(month).name, 0), "docstatus", 1)
		with self.assertRaisesRegex(frappe.ValidationError, "posted"):
			run.start(month.name, "send_back", reason="Test")

	def test_120_people(self):
		"""Above 30 people a month is worked on in the background, as the user who asked."""
		for number in range(3, 120):
			fx.make_employee(COMPANY, number)
		queued = []

		def run_now(method, **job):
			if method is run.work_in_background:
				queued.append(job["step"])
				run.do(job["name"], job["step"], job["arguments"])

		with patch.object(frappe, "enqueue", run_now), fx.use_trial_calculation():
			month = fx.run_month(COMPANY, MONTH)
			self.assertEqual(len(self.slips(month, 1)), 120)
			self.assertEqual((month.number_of_slips, month.total_net), (120, 120 * 186_671_535))
			fx.step(month, "send_back", reason="Test")
		self.assertEqual(queued, ["approve_inputs", "calculate", "approve", "send_back"])
		self.assertEqual(self.slips(month, 0) + self.slips(month, 1), [])
		self.assert_nothing_in_the_ledger()

	def test_an_error_in_the_background_is_shown(self):
		month = fx.run_month(COMPANY, MONTH, until="Calculated")
		with (
			patch.object(run.Calculate, "do", side_effect=RuntimeError("no connection")),
			patch.object(frappe.db, "rollback"),
			patch.object(frappe.db, "commit"),
			patch.object(frappe, "log_error") as logged,
		):
			run.work_in_background(month.name, "calculate", {})
		logged.assert_called_once()
		self.assertIn("no connection", month.reload().problems[0].message)

	def test_nothing_is_done_by_hand(self):
		month = fx.run_month(COMPANY, MONTH, until="Calculated")
		entry = self.entry(month)
		for action in (
			fx.make_payroll_entry(COMPANY, MONTH).insert,
			fx.make_payroll_entry(COMPANY, MONTH).fill_employee_details,
			entry.create_salary_slips,
			entry.submit_salary_slips,
			entry.cancel,
		):
			with self.assertRaisesRegex(frappe.ValidationError, "by the Payroll Month only"):
				action()

	def test_other_periods_are_refused(self):
		for start, end in ((MONTH.start, MONTH.start), (frappe.utils.add_days(MONTH.start, 1), MONTH.end)):
			with (
				locks.own_action("test"),
				self.assertRaisesRegex(frappe.ValidationError, "whole Jalali month"),
			):
				fx.make_payroll_entry(COMPANY, MONTH, start_date=start, end_date=end).insert()

	def test_wages_are_not_paid_with_a_bank_entry(self):
		with self.assertRaisesRegex(frappe.ValidationError, "Payroll Payment"):
			fx.make_payroll_entry(COMPANY, MONTH).make_bank_entry()

	def test_a_company_without_iranian_payroll_keeps_hrms(self):
		entry = fx.make_payroll_entry(OTHER, MONTH)
		methods = {
			"validate_payroll_payable_account": (),
			"fill_employee_details": (),
			"create_salary_slips": (),
			"submit_salary_slips": (),
			"cancel": (),
			"make_bank_entry": (),
			"delete_linked_salary_slips": (),
		}
		for name, arguments in methods.items():
			with patch.object(PayrollEntry, name) as original:
				getattr(entry, name)(*arguments)
			original.assert_called_once()

	def test_replaced_documents_are_refused(self):
		hooks = frappe.get_hooks("doc_events", app_name="iranian_erpnext_hr")
		for doctype in guards.REPLACED:
			self.assertIn("before_insert", hooks[doctype], doctype)
			with self.assertRaisesRegex(frappe.ValidationError, "Iranian payroll has"):
				guards.refuse_replaced(frappe.get_doc({"doctype": doctype, "company": COMPANY}))
			guards.refuse_replaced(frappe.get_doc({"doctype": doctype, "company": OTHER}))

	def test_rules_are_not_switched_during_payroll(self):
		fx.run_month(COMPANY, MONTH, until="Calculated")
		settings = frappe.get_doc("Payroll Company Settings", COMPANY)
		settings.enabled = 0
		with self.assertRaises(frappe.ValidationError):
			settings.save()
