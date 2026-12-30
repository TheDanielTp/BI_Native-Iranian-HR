"""Payroll months from the inputs to the approved slips. The amounts are worked out by hand in the comments."""

from datetime import timedelta
from io import BytesIO

import frappe
from frappe.utils import add_days
from openpyxl import load_workbook
from rahparvaz.tests.fixtures import ledger_account, make_jalali_year, make_journal

from iranian_erpnext_hr.inputs import amounts, sheet, times
from iranian_erpnext_hr.payroll import run
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.records import RECORD, store
from iranian_erpnext_hr.tests import fixtures as fx

COMPANY = "_Test Payroll Months"
FIRST, SECOND, THIRD = (PayrollMonth(1470, number) for number in (1, 2, 3))
WAGE = 6_000_000


class MonthTestCase(fx.PayrollTestCase):
	COMPANY, ABBR = COMPANY, "_TPM"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		fx.make_payroll_company(cls.COMPANY, cls.ABBR)
		make_jalali_year(f"_Test {cls.ABBR} 1470", 1470, [cls.COMPANY])
		fx.make_basis(cls.COMPANY)

	def hired(self, number, wage=WAGE, contract=None, **values):
		person = fx.make_employee(self.COMPANY, number, hire=False, values=values.pop("person", None))
		fx.make_contract(person, **(contract or {}))
		fx.make_order(person, wage=wage, **values)
		return person

	def refused(self, text):
		return self.assertRaisesRegex(frappe.ValidationError, text)

	def amounts(self, month, person, table="earnings"):
		return {row.salary_component: row.amount for row in fx.slip_of(month, person).get(table)}

	def net(self, month, person):
		return fx.slip_of(month, person).net_pay


class TestTwoMonths(MonthTestCase):
	def test_every_rial_of_two_months(self):
		saver, worker = self.hired("saver"), self.hired("worker")
		savings = fx.make_deduction_type(COMPANY, "Savings", "Savings or Insurance", employer=True)
		loans = fx.make_deduction_type(COMPANY, "Loan", "Loan")
		fx.make_plan(
			saver,
			savings,
			FIRST.start,
			amount_rule="Percentage",
			percent=5,
			percent_of="Fixed Wage",
			employer_rule="Same as the Employee",
		)
		loan = fx.make_plan(
			saver,
			loans,
			add_days(FIRST.start, 9),
			amount=25_000_000,
			total=50_000_000,
			repaid_before=10_000_000,
		)
		self.assertEqual(frappe.utils.getdate(loan.from_date), FIRST.start)
		journal = make_journal(
			COMPANY,
			FIRST.start,
			ledger_account(COMPANY, root_type="Expense", account_type=""),
			ledger_account(COMPANY, account_type="Cash"),
			5_000_000,
		)

		first = fx.open_month(COMPANY, FIRST)
		fx.make_batch(first, (saver, "BONUS", 10_000_000))
		fx.make_batch(first, (saver, "INKIND", 5_000_000), mode=amounts.ALREADY_PAID, voucher=journal.name)
		fx.attend(first, {worker: {"overtime": "20:00"}})
		fx.go_on(first)
		# 31 x 6,000,000 + 30,000,000 + 22,000,000 = 238,000,000 insurable, and the bonus
		self.assertEqual(
			self.amounts(first, saver),
			{
				fx.item("BASE"): 186_000_000,
				fx.item("HOUSING"): 30_000_000,
				fx.item("GOODS"): 22_000_000,
				fx.item("BONUS"): 10_000_000,
			},
		)
		# 7 % of 238,000,000; 5 % of 186,000,000; an instalment
		self.assertEqual(
			self.amounts(first, saver, "deductions"),
			{fx.item("SSO_EE"): 16_660_000, "_Test Loan": 25_000_000, "_Test Savings": 9_300_000},
		)
		self.assertEqual(
			self.amounts(first, saver, "employer_contributions"),
			{fx.item("SSO_ER"): 47_600_000, fx.item("SSO_UN"): 7_140_000, "_Test Savings Share": 9_300_000},
		)
		self.assertEqual(self.net(first, saver), 248_000_000 - 16_660_000 - 25_000_000 - 9_300_000)
		# overtime: 20 x 6,000,000 / (44/6) x 1.4 = 22,909,090.9; 7 % of 260,909,091 = 18,263,636.4
		self.assertEqual(self.amounts(first, worker)[fx.item("OVERTIME")], 22_909_091)
		self.assertEqual(self.net(first, worker), 260_909_091 - 18_263_636)
		self.assertEqual(first.total_net, 197_040_000 + 242_645_455)
		self.assertEqual(first.total_employer, 64_040_000 + 60_009_091)  # 23 % of 260,909,091
		# what was given already is in the record and not in the pay
		lines = [(row.side, row.amount) for row in fx.record_of(first, saver).lines if row.taxable == 0]
		self.assertIn(("Information", 5_000_000), lines)

		second = fx.run_month(COMPANY, SECOND, work={worker: {"unpaid_leave": 2, "absence": 3}})
		# the loan ends: 50 - 10 - 25 = 15 million are left
		self.assertEqual(self.amounts(second, saver, "deductions")["_Test Loan"], 15_000_000)
		self.assertEqual(self.net(second, saver), 238_000_000 - 16_660_000 - 15_000_000 - 9_300_000)
		# 26 of 31 days: 156,000,000 + 25,161,290 + 18,451,613 = 199,612,903; 7 % = 13,972,903
		self.assertEqual(list(self.amounts(second, worker).values()), [156_000_000, 25_161_290, 18_451_613])
		self.assertEqual(self.net(second, worker), 185_640_000)
		slip = fx.slip_of(second, worker)
		self.assertEqual((slip.payment_days, slip.leave_without_pay), (26, 5))

		third = fx.run_month(COMPANY, THIRD)
		self.assertNotIn("_Test Loan", self.amounts(third, saver, "deductions"))

	def test_year_to_date_tax_and_rounding(self):
		"""Year to date, the tax of two months together is the tax of their sum; the payment is rounded and the rest is kept."""
		fx.make_policy(COMPANY, FIRST.start, tax_method="Year to Date")
		frappe.db.set_value("Payroll Company Settings", COMPANY, "net_multiple", 10_000)
		rich = self.hired("rich", wage=20_000_000)
		first = fx.open_month(COMPANY, FIRST)
		fx.attend(first)
		fx.make_batch(first, (rich, "BONUS", 100_000_000))
		fx.go_on(first)
		# 620,000,000 + 52,000,000 = 672,000,000 insurable; 7 % = 47,040,000; with the bonus 724,960,000 taxable
		# a month: 400 million free, 10 % up to 800 million
		self.assertEqual(self.amounts(first, rich, "deductions")[fx.item("TAX")], 32_496_000)
		# 772,000,000 - 47,040,000 - 32,496,000 = 692,464,000 -> 4,000 are carried
		self.assertEqual(self.net(first, rich), 692_460_000)
		second = fx.run_month(COMPANY, SECOND)
		# 1,349,920,000 in two months: 10 % of 549,920,000 less what was withheld
		self.assertEqual(self.amounts(second, rich, "deductions")[fx.item("TAX")], 54_992_000 - 32_496_000)
		self.assertEqual(self.amounts(second, rich)[fx.item("ROUND_IN")], 4_000)
		# 672,000,000 + 4,000 - 47,040,000 - 22,496,000 = 602,468,000
		self.assertEqual(self.net(second, rich), 602_460_000)

	def test_what_does_not_fit_is_carried(self):
		person = self.hired("owes")
		month = fx.open_month(COMPANY, FIRST)
		kind = fx.make_deduction_type(COMPANY, "Debt", "Other")
		court = fx.make_deduction_type(COMPANY, "Court", "Court Order", limited=1)
		plan = fx.make_plan(person, kind, FIRST.start, amount=300_000_000, to_date=FIRST.end)
		limited = fx.make_plan(person, court, FIRST.start, amount=100_000_000, total=100_000_000)
		fx.attend(month)
		fx.go_on(month)
		# a quarter of 238,000,000 is 59,500,000, but only 221,340,000 - 31 x 5,541,850 is above the minimum wage
		self.assertEqual(self.amounts(month, person, "deductions")["_Test Court"], 49_542_650)
		self.assertEqual(self.net(month, person), 0)
		rest = 300_000_000 - (221_340_000 - 49_542_650)
		second = fx.run_month(COMPANY, SECOND)
		taken = self.amounts(second, person, "deductions")
		self.assertEqual(taken["_Test Court"], 49_542_650)  # all that fits, of 50,457,350 left
		self.assertEqual(taken["_Test Debt"], rest, "the plan has ended, but the rest is still owed")
		third = fx.run_month(COMPANY, THIRD)
		taken = self.amounts(third, person, "deductions")
		self.assertEqual(taken["_Test Court"], 100_000_000 - 2 * 49_542_650)
		self.assertNotIn("_Test Debt", taken)
		for doc in (plan, limited):
			with self.refused("was deducted already"):
				doc.reload().cancel()

	def test_a_paused_plan_waits_with_its_rest(self):
		person = self.hired("pauses")
		kind = fx.make_deduction_type(COMPANY, "Rent", "Other")
		plan = fx.make_plan(person, kind, FIRST.start, amount=230_000_000)
		fx.run_month(COMPANY, FIRST)
		plan.reload()
		plan.append("pauses", {"from_date": SECOND.start, "to_date": SECOND.start, "reason": "Illness"})
		plan.save()
		second = fx.run_month(COMPANY, SECOND)
		self.assertNotIn("_Test Rent", self.amounts(second, person, "deductions"))
		third = fx.open_month(COMPANY, THIRD)
		plan.reload()
		plan.append("pauses", {"from_date": FIRST.start, "to_date": FIRST.start, "reason": "Too late"})
		with self.refused("is Approved"):
			plan.save()
		plan.reload()
		plan.to_date = SECOND.end
		plan.save()
		fx.attend(third)
		fx.go_on(third)
		# 230,000,000 - 221,340,000
		self.assertEqual(self.amounts(third, person, "deductions")["_Test Rent"], 8_660_000)

	def test_premium_for_each_covered_person(self):
		child = {
			"relation": "Child",
			"person_name": "One",
			"birth_date": "2020-01-01",
			"insured_from": add_days(SECOND.start, 5),
		}
		person = self.hired("covered", person={"ir_dependants": [child]})
		kind = fx.make_deduction_type(
			COMPANY, "Premium", "Savings or Insurance", employer=True, tax_deductible=1
		)
		fx.make_plan(
			person,
			kind,
			FIRST.start,
			amount_rule="Per Covered Person",
			amount=2_000_000,
			employer_rule="Amount",
			employer_amount=1_000_000,
		)
		first, second = fx.run_month(COMPANY, FIRST), fx.run_month(COMPANY, SECOND)
		self.assertEqual(self.amounts(first, person, "deductions")["_Test Premium"], 2_000_000)
		self.assertEqual(self.amounts(second, person, "deductions")["_Test Premium"], 4_000_000)
		self.assertEqual(
			self.amounts(second, person, "employer_contributions")["_Test Premium Share"], 2_000_000
		)


class TestInputs(MonthTestCase):
	def summary(self, month, site=None, **values):
		doc = {"doctype": "Monthly Work Summary", "payroll_month": month.name, **values}
		return frappe.get_doc({**doc, "site": site or fx.make_site(COMPANY)})

	def test_two_sites_and_a_change_of_terms(self):
		person = self.hired("moves")
		other = fx.make_site(COMPANY, "Second Site")
		raised = add_days(FIRST.start, 10)
		fx.make_order(person, "Promotion", effective_from=raised, wage=7_000_000)
		month = fx.open_month(COMPANY, FIRST)
		first = self.summary(month)
		first.list_employees()
		self.assertEqual([row.days for row in first.rows], [10, 21], "cut where the terms change")
		first.rows[1].days = 6
		first.insert().submit()
		fx.step(month, "approve_inputs", ["have 16 days"])
		second = self.summary(month, other, rows=[{"employee": person, "from_date": raised, "days": 15}])
		second.insert().submit()
		fx.go_on(month)
		record = fx.record_of(month, person)
		base = [(row.site, row.amount) for row in record.lines if row.salary_component == fx.item("BASE")]
		self.assertEqual(base, [(first.site, 60_000_000), (first.site, 42_000_000), (other, 105_000_000)])
		self.assertEqual(record.site, other)

	def test_rows_over_a_change(self):
		"""A child is born: overtime needs no dates, because an hour is worth the same. Absence and a new wage do."""
		born = add_days(FIRST.start, 10)
		child = {"relation": "Child", "person_name": "One", "birth_date": born, "for_child": 1}
		person = self.hired("parent", person={"ir_dependants": [child]})
		month = fx.open_month(COMPANY, FIRST)
		row = {"employee": person, "days": 31, "overtime": "20:00"}
		summary = self.summary(month, rows=[{**row, "absence": 1}]).insert()
		with self.refused("Enter a row of its own"):
			summary.submit()
		summary.reload()
		summary.rows[0].absence = 0
		summary.submit()
		fx.go_on(month, until="Calculated")
		self.assertEqual(self.amounts(month, person)[fx.item("OVERTIME")], 22_909_091)
		# 3 x 5,541,850 for 21 of 31 days
		self.assertEqual(self.amounts(month, person)[fx.item("CHILD")], 11_262_469)
		promoted = self.hired("promoted")
		fx.make_order(promoted, "Promotion", effective_from=born, wage=7_000_000)
		fx.step(month, "send_back", reason="Test")
		second = self.summary(
			month, fx.make_site(COMPANY, "Second Site"), rows=[{**row, "employee": promoted}]
		)
		with self.refused("Enter a row of its own"):
			second.insert().submit()

	def test_wrong_rows(self):
		person = self.hired("wrong")
		month = fx.open_month(COMPANY, FIRST)
		for values, message in (
			({"days": 32}, "only 31 days"),
			({"overtime": "10.5"}, "not a time"),
			({"overtime": "10:75"}, "not a time"),
			({"days": 5, "paid_leave": 6}, "more days of leave"),
			({"shift_days": 5}, "shifts and the shift days together"),
			({"from_date": add_days(FIRST.start, -1)}, "outside the month"),
		):
			with self.subTest(values), self.refused(message):
				self.summary(month, rows=[{"employee": person, **values}]).insert()
		with self.refused("overlap"):
			self.summary(month, rows=[{"employee": person}, {"employee": person, "days": 3}]).insert()
		draft = self.summary(month, rows=[{"employee": person, "overtime": "125"}]).insert()
		self.assertEqual((draft.rows[0].days, draft.rows[0].overtime), (31, "125:00"))
		self.assertIn("More than 4 hours", draft.rows[0].warning)
		with self.refused("already the work summary"):
			self.summary(month, rows=[{"employee": person}]).insert()
		fx.step(month, "approve_inputs", ["is a draft", "is in no Monthly Work Summary"])
		stranger = fx.make_employee(COMPANY, "left", left=add_days(FIRST.start, 4))
		draft.reload()
		draft.append("rows", {"employee": stranger})
		draft.save()
		with self.refused("not employed on every day"):
			draft.submit()

	def test_hourly_contract_and_fee(self):
		hourly = self.hired("hourly", wage=1_000_000, contract={"kind": "Hourly"})
		fee = [{"salary_component": fx.item("FEE"), "unit": "Per Month", "amount": 100_000_000}]
		consultant = self.hired("consultant", wage=0, contract={"kind": "Consultant"}, items=fee)
		month = fx.run_month(
			COMPANY,
			FIRST,
			until="Calculated",
			work={hourly: {"worked": "50:30", "insured_days": 31}},
		)
		self.assertEqual(self.amounts(month, hourly)[fx.item("BASE")], 50_500_000)
		self.assertEqual(self.amounts(month, consultant), {fx.item("FEE"): 100_000_000})

	def test_batches(self):
		person = self.hired("batch")
		month = fx.open_month(COMPANY, FIRST)
		fine = fx.make_component("_Test Fine", "Deduction")
		for rows, values, message in (
			([(person, "BASE", 1)], {}, "is calculated"),
			([(person, "SSO_EE", 1)], {}, "is calculated"),
			([(person, fx.make_component("_Test Unknown", "Earning"), 1)], {}, "does not say how"),
			([(person, "BONUS", 0)], {}, "above zero"),
			([(person, "INKIND", 1)], {"mode": amounts.ALREADY_PAID}, "Enter the voucher"),
			([(person, "INKIND", 1)], {"mode": amounts.ALREADY_PAID, "voucher": "X"}, "is no submitted"),
		):
			with self.subTest(message), self.refused(message):
				fx.make_batch(month, *rows, **values)
		batch = fx.make_batch(month, (person, "BONUS", 5_000_000), (person, fine, 1_000_000))
		self.assertEqual((batch.total, batch.number_of_people), (6_000_000, 1))
		fx.attend(month)
		fx.go_on(month, until="Calculated")
		self.assertEqual(self.net(month, person), 221_340_000 + 5_000_000 - 1_000_000)

	def test_additional_salary_of_hrms(self):
		person = self.hired("additional")
		values = {"doctype": "Additional Salary", "employee": person, "company": COMPANY, "currency": "IRR"}
		values.update({"salary_component": fx.item("BONUS"), "overwrite_salary_structure_amount": 0})
		extra = frappe.get_doc({**values, "amount": 3_000_000, "payroll_date": FIRST.start}).insert()
		extra.submit()
		recurring = {"is_recurring": 1, "from_date": SECOND.start, "to_date": SECOND.end}
		frappe.get_doc({**values, **recurring, "amount": 4_000_000}).insert().submit()
		first = fx.run_month(COMPANY, FIRST)
		self.assertEqual(self.amounts(first, person)[fx.item("BONUS")], 3_000_000)
		second = fx.run_month(COMPANY, SECOND)
		self.assertEqual(self.amounts(second, person)[fx.item("BONUS")], 4_000_000)
		with self.refused("inputs of"):
			extra.reload().cancel()

	def test_a_company_that_starts_during_the_year(self):
		person = self.hired("opening")
		month = fx.open_month(COMPANY, SECOND)
		fx.attend(month)
		fx.step(month, "approve_inputs")
		fx.step(month, "calculate", ["Payroll Opening Balance"])
		self.assertEqual(month.status, "Inputs Approved")
		with self.refused("at most 1 months"):
			fx.make_opening(person, SECOND.start, tax_months=2)
		with self.refused("how many months"):
			fx.make_opening(person, SECOND.start, taxable=5)
		fx.make_opening(person, SECOND.start, tax_months=1, taxable=221_340_000, rounding=2_000)
		fx.step(month, "calculate")
		snapshot, _result = store.read(fx.record_of(month, person).name)
		self.assertEqual((snapshot.year_before.months, snapshot.year_before.taxable), (1, 221_340_000))
		self.assertEqual(self.amounts(month, person)[fx.item("ROUND_IN")], 2_000)

	def test_times(self):
		for text, expected in (("10:30", 630), ("۱۰:۳۰", 630), ("7", 420), (8, 480), (8.0, 480), ("", 0)):
			self.assertEqual(times.minutes(text), expected)
		self.assertEqual(times.minutes(timedelta(hours=30, minutes=15)), 1815)
		for text in ("10.5", "10,30", "x", -1):
			with self.assertRaises(ValueError):
				times.minutes(text)

	def test_excel(self):
		people = [self.hired("excel one"), self.hired("excel two")]
		month = fx.open_month(COMPANY, FIRST)
		draft = self.summary(month)
		draft.list_employees()
		draft.insert()
		for language in ("en", "fa"):
			with self.subTest(language):
				previous, frappe.local.lang = frappe.local.lang, language
				try:
					content = sheet.write(draft, draft.TABLE)
				finally:
					frappe.local.lang = previous
				self.assertEqual(sheet.read(draft, draft.TABLE, content), [])
		book = load_workbook(BytesIO(content))
		page = book.worksheets[0]
		columns = [name for name, _label, _field in draft.TABLE.columns()]
		page.cell(2, columns.index("overtime") + 1, "۱۲:۳۰")
		page.cell(2, columns.index("days") + 1, "۳۰")
		page.delete_rows(3)
		stream = BytesIO()
		book.save(stream)
		found = sheet.read(draft, draft.TABLE, stream.getvalue())
		self.assertEqual(len(found), 2, found)
		self.assertIn("31 → 30", found[0])
		self.assertIn("- → 12:30", found[0])
		self.assertIn("Removed", found[1])
		self.assertEqual([row.employee for row in draft.rows], people[:1])
		page.cell(2, columns.index("overtime") + 1, "much")
		page.cell(2, 1, "nobody")
		stream = BytesIO()
		book.save(stream)
		with self.refused("(?s)no employee with the number.*not a time"):
			sheet.read(draft, draft.TABLE, stream.getvalue())


class TestSteps(MonthTestCase):
	def test_months_follow_each_other(self):
		self.hired("steps")
		first = fx.open_month(COMPANY, FIRST)
		self.assertEqual(first.name, "_TPM-1470-01")
		with self.refused("follow each other"):
			fx.open_month(COMPANY, THIRD)
		second = run.next_month(first)
		self.assertEqual(second.jalali, SECOND)
		with self.refused("Only the last month"):
			first.delete()
		fx.attend(second)
		fx.step(second, "approve_inputs")
		with self.refused("Approve"):
			run.start(second.name, "calculate")
		for field, value in (("status", "Closed"), ("total_net", 5)):
			second.reload()
			second.set(field, value)
			with self.refused("with its buttons only"):
				second.save()

	def test_the_one_who_calculates_does_not_approve(self):
		self.hired("two persons")
		month = fx.run_month(COMPANY, FIRST, until="Calculated")
		with self.refused("Somebody else"):
			run.start(month.name, "approve")
		fx.approve(month)
		self.assertEqual([row.action for row in month.steps], ["Inputs approved", "Calculated", "Approved"])

	def test_steps_are_only_possible_in_their_status(self):
		self.hired("status")
		month = fx.open_month(COMPANY, FIRST)
		for step in ("calculate", "approve", "close"):
			with self.subTest(step), self.refused("not possible"):
				run.start(month.name, step)
		fx.attend(month)
		fx.go_on(month)
		with self.refused("Enter the reason"):
			run.start(month.name, "send_back", reason=" ")
		second = fx.run_month(COMPANY, SECOND)
		with self.refused("Send it back first"):
			run.start(month.name, "send_back", reason="Test")
		with self.refused("Close .* first"):
			run.start(second.name, "close")
		fx.step(month, "close")
		with self.refused("never opens again"):
			run.start(month.name, "send_back", reason="Test")

	def test_a_live_month_is_not_closed_without_posting(self):
		self.hired("live")
		frappe.db.set_value("Payroll Company Settings", COMPANY, "live_from", FIRST.start)
		frappe.clear_document_cache("Payroll Company Settings", COMPANY)
		month = fx.run_month(COMPANY, FIRST)
		with self.refused("Post the payroll"):
			run.start(month.name, "close")

	def test_settings_of_the_monthly_run(self):
		self.hired("settings")
		settings = frappe.get_doc("Payroll Company Settings", COMPANY)
		settings.update({"live_from": add_days(SECOND.start, 5), "net_multiple": 0}).save()
		self.assertEqual((str(settings.live_from), settings.net_multiple), (str(SECOND.start), 1))
		settings.live_from = None
		settings.save()
		fx.step(fx.run_month(COMPANY, FIRST), "close")
		for start, refused in ((FIRST.start, True), (SECOND.start, False)):
			settings.reload()
			settings.live_from = start
			if refused:
				with self.subTest(start=start), self.refused("already closed as a trial"):
					settings.save()
			else:
				settings.save()

	def test_somebody_joins_and_somebody_leaves_the_month(self):
		person = self.hired("stays")
		gone = self.hired("goes")
		month = fx.run_month(COMPANY, FIRST, until="Calculated")
		fx.make_order(gone, "End", last_day=FIRST.start)
		late = self.hired("late")
		fx.approve(month, ["missing or no longer", "changed after the calculation"])
		fx.step(month, "calculate", ["not employed", "do not add up"])
		self.assertEqual(month.status, "Inputs Approved")
		self.assertTrue(fx.slip_of(month, person))
		self.assertFalse(frappe.db.exists("Salary Slip", {"employee": late}))

	def test_records(self):
		person = self.hired("records")
		month = fx.run_month(COMPANY, FIRST, until="Calculated")
		draft = fx.record_of(month, person)
		self.assertEqual(draft.status, "Draft")
		fx.step(month, "calculate", everybody=True)
		self.assertEqual(frappe.get_all(RECORD, {"employee": person}, pluck="name"), [draft.name])
		fx.approve(month)
		self.assertEqual(draft.reload().status, "Active")
		self.assertEqual(draft.net_pay, self.net(month, person))
		self.assertTrue(draft.policy and len(draft.parameter_sets.splitlines()) == 3)
		fx.step(month, "send_back", reason="Test")
		self.assertEqual(draft.reload().status, "Superseded")
		fx.step(month, "calculate")
		self.assertEqual(frappe.db.count(RECORD, {"employee": person}), 2)

	def test_the_checklist(self):
		self.hired("checklist")
		month = fx.open_month(COMPANY, FIRST)

		def done():
			return [row["done"] for row in run.checklist(month)]

		self.assertEqual(done(), [False, None, None, False, None, False, None, None])
		self.assertIn("Head Office", run.checklist(month)[0]["detail"])
		fx.attend(month)
		fx.go_on(month)
		self.assertEqual(done(), [True, None, None, True, None, True, None, None])
