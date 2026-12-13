"""Saved salary slips of a company with Iranian payroll, and of one without."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import getdate
from hrms.payroll.doctype.salary_slip.salary_slip import SalarySlip
from rahparvaz.tests.fixtures import make_jalali_year

from iranian_erpnext_hr.hrms_adapter import seams
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.month import PayrollMonth, validate_whole_month
from iranian_erpnext_hr.tests import fixtures as fx

COMPANY, OTHER = "_Test Iranian Payroll Slip", "_Test HRMS Payroll Slip"


class TestPayrollMonth(IntegrationTestCase):
	def test_lengths_and_dates(self):
		for year, month, start, end, days in (
			(1405, 1, "2026-03-21", "2026-04-20", 31),
			(1405, 7, "2026-09-23", "2026-10-22", 30),
			(1405, 12, "2027-02-20", "2027-03-20", 29),
			(1408, 12, "2030-02-19", "2030-03-20", 30),
		):
			period = PayrollMonth(year, month)
			self.assertEqual((period.start, period.end, period.days), (getdate(start), getdate(end), days))
			self.assertEqual(PayrollMonth.of(start), period)
			self.assertEqual(PayrollMonth.of(end), period)

	def test_tax_year(self):
		self.assertEqual(PayrollMonth(1405, 8).tax_year, (getdate("2026-03-21"), getdate("2027-03-20")))

	def test_only_whole_months(self):
		self.assertEqual(validate_whole_month("2027-02-20", "2027-03-20"), (1405, 12))
		# what HRMS proposes for Esfand, and a month that is a day too long
		for start, end in (
			("2026-03-21", "2026-03-31"),
			("2027-02-20", "2027-03-21"),
			("2027-02-01", "2027-02-28"),
		):
			with self.assertRaises(frappe.ValidationError):
				validate_whole_month(start, end)


class TestSalarySlip(fx.PayrollTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		fx.make_payroll_company(COMPANY, "_TIPS")
		fx.make_payroll_company(OTHER, "_THPS", enabled=False)
		for year in (1470, 1471):
			make_jalali_year(f"_Test Slip {year}", year, [COMPANY, OTHER])
		cls.employee = fx.make_employee(COMPANY, "slip")

	def month(self, month):
		"""The only month of the company, with full attendance."""
		if frappe.db.exists("Payroll Month", {"company": COMPANY, "start_date": month.start}):
			return
		frappe.db.delete("Payroll Month", {"company": COMPANY})
		doc = fx.open_month(COMPANY, month)
		fx.bring_balances(doc)
		fx.attend(doc)
		return doc

	def slip(self, month, employee=None, **values):
		return frappe.get_doc(
			{
				"doctype": "Salary Slip",
				"employee": employee or self.employee,
				"company": COMPANY,
				"posting_date": month.end,
				"payroll_frequency": "Monthly",
				"start_date": month.start,
				"end_date": month.end,
				"currency": "IRR",
				"exchange_rate": 1,
				**values,
			}
		)

	def saved(self, month, *args, **kwargs):
		self.month(month)
		return self.save(self.slip(month, *args, **kwargs))

	def save(self, slip):
		with fx.use_trial_calculation(), locks.own_action("test"):
			slip.save()
		return frappe.get_doc("Salary Slip", slip.name)

	def test_engine_amounts_are_saved_and_hrms_calculates_nothing(self):
		with (
			patch.object(SalarySlip, "calculate_component_amounts") as components,
			patch.object(SalarySlip, "compute_income_tax_breakup") as tax,
			patch.object(SalarySlip, "calculate_lwp_or_ppl_based_on_leave_application") as leave,
		):
			slip = self.saved(PayrollMonth(1470, 2))
		for method in (components, tax, leave):
			method.assert_not_called()
		self.assertEqual((slip.total_working_days, slip.payment_days), (31, 31))
		self.assertEqual(
			[(row.salary_component, row.amount) for row in slip.earnings],
			[(fx.BASE, 171_797_350), (fx.HOUSING, 30_000_000)],
		)
		self.assertEqual([row.amount for row in slip.deductions], [14_125_814, 1_000_001])
		self.assertEqual([row.amount for row in slip.employer_contributions], [46_413_390])
		self.assertEqual(slip.gross_pay, 201_797_350)
		self.assertEqual(slip.total_deduction, 15_125_815)
		self.assertEqual(slip.net_pay, 186_671_535)
		self.assertEqual((slip.base_gross_pay, slip.base_net_pay), (slip.gross_pay, slip.net_pay))

	def test_dates_are_kept(self):
		for month in (PayrollMonth(1470, 1), PayrollMonth(1470, 7), PayrollMonth(1470, 12)):
			slip = self.save(self.saved(month))
			self.assertEqual((slip.start_date, slip.end_date), (month.start, month.end))
			self.assertEqual(slip.payment_days, month.days)

	def test_saving_again_keeps_the_rows(self):
		slip = self.saved(PayrollMonth(1470, 2))
		rows = [row.name for row in slip.earnings + slip.deductions]
		slip.earnings[0].amount = 1  # typed in by hand: the engine decides
		slip = self.save(slip)
		self.assertEqual([row.name for row in slip.earnings + slip.deductions], rows)
		self.assertEqual(slip.net_pay, 186_671_535)

	def test_part_months(self):
		month = PayrollMonth(1470, 3)
		joined = fx.make_employee(COMPANY, "joined", joined=frappe.utils.add_days(month.start, 10))
		left = fx.make_employee(COMPANY, "left", left=frappe.utils.add_days(month.start, 14))
		self.assertEqual(self.saved(month, joined).payment_days, 21)
		self.assertEqual(self.saved(month, left).payment_days, 15)

	def test_year_to_date_follows_the_tax_year(self):
		first = self.saved(PayrollMonth(1470, 12))
		first.db_set("docstatus", 1)
		self.assertEqual(self.saved(PayrollMonth(1471, 1)).year_to_date, 201_797_350 - 15_125_815)
		other = self.saved(PayrollMonth(1470, 11))
		other.db_set("docstatus", 1)
		esfand = frappe.get_doc("Salary Slip", first.name)
		esfand.compute_year_to_date()
		self.assertEqual(esfand.year_to_date, first.net_pay + other.net_pay)

	def test_other_periods_are_refused(self):
		month = PayrollMonth(1470, 2)
		with self.assertRaises(frappe.ValidationError):
			self.saved(month, end_date=month.end - frappe.utils.datetime.timedelta(days=1))

	def test_a_slip_needs_its_month(self):
		month = PayrollMonth(1470, 2)
		with locks.own_action("test"), self.assertRaisesRegex(frappe.ValidationError, "no Payroll Month"):
			self.slip(month).insert()

	def test_a_slip_is_never_changed_by_hand(self):
		month = PayrollMonth(1470, 2)
		self.month(month)
		refused = self.assertRaisesRegex(frappe.ValidationError, "by the Payroll Month only")
		with refused:
			self.slip(month).insert()
		slip = self.save(self.slip(month))
		for action in (slip.save, slip.submit, slip.delete):
			slip.reload()
			with refused:
				action()
		slip.reload()
		slip.db_set("docstatus", 1)
		slip.reload()
		with refused:
			slip.cancel()

	def test_a_company_without_iranian_payroll_keeps_hrms(self):
		slip = self.slip(PayrollMonth(1470, 2), company=OTHER)
		with (
			patch.object(SalarySlip, "calculate_net_pay") as net,
			patch.object(SalarySlip, "get_working_days_details") as days,
			patch.object(SalarySlip, "get_year_to_date_period") as year,
			patch.object(SalarySlip, "compute_month_to_date") as month,
		):
			slip.calculate_net_pay()
			slip.get_working_days_details()
			slip.get_year_to_date_period()
			slip.compute_month_to_date()
		for method in (net, days, year, month):
			method.assert_called_once()


class TestSeams(IntegrationTestCase):
	def test_installed_hrms_fits(self):
		seams.problems.cache_clear()
		self.assertEqual(seams.problems(), ())

	def test_a_changed_method_is_found(self):
		class Changed:
			def calculate_net_pay(self, something_new):
				pass

		expected = {name: seams.SALARY_SLIP[name] for name in ("calculate_net_pay", "set_net_pay")}
		self.assertEqual(
			seams.changed(Changed, expected), ["Changed.calculate_net_pay", "Changed.set_net_pay"]
		)

	def test_payroll_stops_when_a_method_changed(self):
		with (
			patch.object(seams, "problems", return_value=("SalarySlip.set_net_pay",)),
			self.assertRaisesRegex(frappe.ValidationError, "set_net_pay"),
		):
			seams.check()
