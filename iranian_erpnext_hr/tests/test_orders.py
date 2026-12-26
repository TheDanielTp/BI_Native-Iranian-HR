"""Personnel orders, group orders, and what the calculation gets from them."""

from datetime import timedelta
from fractions import Fraction

import frappe
from frappe.utils import add_days, getdate
from rahparvaz.localization.calendar import format_jalali, from_jalali
from rahparvaz.tests.fixtures import make_jalali_year

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.calculate import calculate
from iranian_erpnext_hr.filing.common import People, end_of_work
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import terms
from iranian_erpnext_hr.personnel.order_run import anniversaries, raised_wage
from iranian_erpnext_hr.snapshot import choices, versions
from iranian_erpnext_hr.snapshot.person import PersonMonth
from iranian_erpnext_hr.tests import fixtures as fx
from iranian_erpnext_hr.tests.fixtures import make_user
from iranian_erpnext_hr.tests.test_personnel import COMPANY, PARENT, PERSIAN, START, PersonnelTestCase

NEXT_YEAR = PayrollMonth(1471, 1).start
MINIMUM = fx.DAILY_WAGE
ALLOWANCES = 52_000_000  # housing and household goods


class OrderTestCase(PersonnelTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.items = {
			code: frappe.db.get_value("Salary Component", {"salary_component_abbr": code, "type": "Earning"})
			for code in ("JOB", "HOUSING", "CHILD", "OVERTIME", "FEE", "TRANSPORT")
		}
		cls.line = fx.make_site(COMPANY, "Line", staff_category="Line Staff")
		department = {"doctype": "Department", "department_name": "_Test Track", "company": COMPANY}
		cls.department = frappe.get_doc(department).insert().name

	def hired(self, wage=MINIMUM, contract=None, values=None, **order):
		name = self.person(**(values or {}))
		fx.make_contract(name, **(contract or {}))
		fx.make_order(name, wage=wage, **order)
		return name

	def item(self, code, unit, amount):
		return {"salary_component": self.items[code], "unit": unit, "amount": amount}

	def order_of(self, person, day=None):
		return frappe.get_doc("Personnel Order", terms.order_on(person, day or START).name)

	def new_year(self, **values):
		legal = {
			"minimum_daily_wage": 7_000_000,
			"raise_rate": 20,
			"raise_per_day": 500_000,
			"housing": 40_000_000,
		}
		return fx.make_parameter_set("Wage", NEXT_YEAR, **{**legal, **values})

	def run_of(self, purpose, **values):
		run = frappe.get_doc(
			{
				"doctype": "Personnel Order Run",
				"company": COMPANY,
				"purpose": purpose,
				"issued_on": NEXT_YEAR,
				**values,
			}
		)
		run.get_employees()
		return run

	def raise_run(self, **values):
		answers = {
			"effective_from": NEXT_YEAR,
			"seniority_in_raise": "Unchanged",
			"items_in_raise": "Unchanged",
		}
		return self.run_of("Yearly Raise", **{**answers, **values})


class TestPersonnelOrder(OrderTestCase):
	def test_pay_and_difference(self):
		person = self.hired()
		first = self.order_of(person)
		self.assertEqual(first.monthly_pay, 31 * MINIMUM + ALLOWANCES)
		self.assertEqual(sum(row.amount for row in first.monthly_items), first.monthly_pay)
		second = fx.make_order(
			person,
			"Promotion",
			effective_from=PayrollMonth(1470, 2).start,
			wage=8_000_000,
			items=[self.item("JOB", "Per Month", 10_000_000)],
		)
		self.assertEqual((second.previous_order, second.previous_wage), (first.name, MINIMUM))
		self.assertEqual(second.monthly_pay, 31 * 8_000_000 + ALLOWANCES + 10_000_000)
		self.assertEqual(second.pay_difference, 31 * (8_000_000 - MINIMUM) + 10_000_000)

	def test_what_is_refused(self):
		person = self.hired()
		later = {"kind": "Promotion", "effective_from": add_days(START, 40)}
		for wrong, message in (
			({"wage": MINIMUM - 1}, "below the minimum"),
			({"wage": MINIMUM + 0.5}, "whole number"),
			({"items": [self.item("OVERTIME", "Per Month", 1)]}, "cannot be in an order"),
			({"items": [self.item("HOUSING", "Per Month", 1)]}, "below the approved amount"),
			({"items": [{"salary_component": fx.BASE, "unit": "Per Day", "amount": 5}]}, "does not say"),
			({"site": fx.make_site(COMPANY, "Shut", to_date=START)}, "closed"),
			({"site": fx.make_site(PARENT)}, "does not belong"),
			({"effective_from": add_days(START, -1)}, "date of joining"),
			({"kind": "Hire"}, "employed already"),
		):
			with self.subTest(message), self.refused(message):
				fx.make_order(person, **{**later, **wrong})
		# a draft with a wrong amount can be kept, and says what is wrong
		frappe.clear_messages()
		fx.make_order(person, submit=False, wage=1, **later)
		self.assertIn("below the minimum", str(frappe.get_message_log()))

	def test_the_first_order_is_a_hire_inside_a_contract(self):
		person = self.person()
		fx.make_contract(person, term="Fixed Term", to_date=add_days(START, 20))
		with self.refused("must be of the kind Hire"):
			fx.make_order(person, "Promotion")
		day = add_days(START, 21)
		with self.refused("outside the contract"):
			fx.make_order(person, effective_from=day)
		draft = fx.make_contract(person, submit=False, from_date=day)
		with self.refused("Submit the contract"):
			fx.make_order(person, effective_from=day, contract=draft.name)

	def test_a_missing_status_stops_the_order(self):
		person = self.person(ir_insurance_periods=[])
		fx.make_contract(person)
		with self.refused("has no Insurance Status"):
			fx.make_order(person)

	def test_the_post_reaches_the_employee(self):
		person = self.hired()
		day = PayrollMonth(1470, 3).start
		values = {"site": self.line, "department": self.department}
		fx.make_order(person, "Transfer", effective_from=day, **values)

		def post():
			return frappe.db.get_value(
				"Employee", person, ["ir_site", "department", "ir_staff_category"], as_dict=True
			)

		terms.sync_employee(person, add_days(day, -1))
		self.assertEqual(post(), {"ir_site": self.site, "department": None, "ir_staff_category": ""})
		terms.sync_employee(person, day)
		self.assertEqual(
			post(), {"ir_site": self.line, "department": self.department, "ir_staff_category": "Line Staff"}
		)

	def test_end_and_hire_again(self):
		person = self.hired()
		last = PayrollMonth(1470, 3).end
		end = fx.make_order(person, "End", last_day=last)
		self.assertEqual(getdate(end.effective_from), last + timedelta(days=1))
		self.assertFalse(end.wage or end.site or end.items)
		self.assertEqual(getdate(frappe.db.get_value("Employee", person, "relieving_date")), last)
		self.assertIsNone(terms.contract_on(person, last + timedelta(days=1)))
		self.assertIn(person, terms.people_of_month(COMPANY, PayrollMonth(1470, 3)))
		self.assertNotIn(person, terms.people_of_month(COMPANY, PayrollMonth(1470, 4)))
		again = PayrollMonth(1470, 8).start
		fx.make_contract(person, from_date=again)
		with self.refused("not employed"):
			fx.make_order(person, "Promotion")
		fx.make_order(person)
		self.assertIn(person, terms.people_of_month(COMPANY, PayrollMonth(1470, 8)))
		self.assertEqual(terms.hired_on(person, NEXT_YEAR), again)
		with self.refused("employed already"):
			end.cancel()

	def test_suspension_and_return(self):
		"""Design 15.4, P6: no pay while suspended, the person stays employed, and a Return or an End follows."""
		person = self.hired(wage=8_000_000)
		day = PayrollMonth(1470, 3).start
		with self.refused("reason"):
			fx.make_order(person, "Suspension", effective_from=day)
		suspension = fx.make_order(person, "Suspension", effective_from=day, reason="_Test inquiry")
		self.assertFalse(suspension.wage or suspension.site or suspension.items)
		self.assertIsNone(frappe.db.get_value("Employee", person, "relieving_date"))
		self.assertNotIn(person, terms.people_of_month(COMPANY, PayrollMonth(1470, 3)))
		with self.refused("suspended"):
			fx.make_order(person, "Promotion", effective_from=add_days(day, 10))
		back = add_days(day, 20)
		with self.refused("nothing to return from"):
			fx.make_order(person, "Return to Work", effective_from=PayrollMonth(1470, 1).start)
		# a Return starts from the terms before the suspension, and is compared with them
		from iranian_erpnext_hr.iranian_erpnext_hr.doctype.personnel_order.personnel_order import (
			present_terms,
		)

		present = present_terms(person, str(add_days(day, 5)))
		self.assertTrue(present["suspended"])
		self.assertEqual(present["wage"], 8_000_000)
		draft = fx.make_order(person, "Return to Work", submit=False, effective_from=back, wage=8_000_000)
		self.assertEqual(draft.previous_wage, 8_000_000)
		terms.sync_employee(person, add_days(day, 1))
		self.assertEqual(frappe.db.get_value("Employee", person, "status"), "Suspended")
		draft.submit()
		terms.sync_employee(person, back)
		self.assertEqual(frappe.db.get_value("Employee", person, "status"), "Active")
		self.assertIn(person, terms.people_of_month(COMPANY, PayrollMonth(1470, 3)))
		self.assertEqual(terms.order_on(person, back).kind, "Return to Work")
		# an End is possible while suspended
		other = self.hired()
		fx.make_order(other, "Suspension", effective_from=day, reason="_Test inquiry")
		fx.make_order(other, "End", last_day=PayrollMonth(1470, 3).end)

	def test_cancelling_an_end(self):
		person = self.hired()
		end = fx.make_order(person, "End", last_day=PayrollMonth(1470, 3).end)
		end.cancel()
		self.assertIsNone(frappe.db.get_value("Employee", person, "relieving_date"))
		self.assertIsNotNone(terms.contract_on(person, NEXT_YEAR))

	def test_backwards_and_on_the_same_day(self):
		person = self.hired()
		day = PayrollMonth(1470, 5).start
		later = fx.make_order(person, "Promotion", effective_from=day, wage=9_000_000)
		correction = fx.make_order(person, "Correction", effective_from=day, wage=9_500_000)
		self.assertEqual(terms.order_on(person, day).name, correction.name)
		self.assertEqual(correction.previous_order, later.name)
		frappe.clear_messages()
		earlier = fx.make_order(
			person, "Promotion", effective_from=PayrollMonth(1470, 3).start, wage=7_000_000
		)
		self.assertIn(later.name, str(frappe.get_message_log()))
		self.assertEqual(terms.order_on(person, day).name, correction.name)
		self.assertEqual(terms.order_on(person, day - timedelta(days=1)).name, earlier.name)

	def test_a_draft_that_was_overtaken_is_not_submitted(self):
		person = self.hired()
		day = PayrollMonth(1470, 5).start
		draft = fx.make_order(person, "Promotion", submit=False, effective_from=day, wage=9_000_000)
		fx.make_order(person, "Promotion", effective_from=add_days(day, -1), wage=8_000_000)
		with self.refused("Save the draft again"):
			draft.submit()
		draft.reload()
		draft.save()
		self.assertEqual(draft.previous_wage, 8_000_000)
		draft.submit()

	def test_a_used_order_is_not_cancelled(self):
		make_jalali_year("_Test Orders 1470", 1470, [COMPANY])
		person, month = self.hired(), PayrollMonth(1470, 2)
		paid = fx.run_month(COMPANY, month, until="Closed")
		self.assertEqual(paid.number_of_slips, 1)
		with self.refused("cannot be cancelled"):
			self.order_of(person).cancel()
		frappe.clear_messages()
		late = fx.make_order(person, "Correction", effective_from=month.start, wage=6_000_000)
		self.assertIn(paid.name, str(frappe.get_message_log()))
		self.assertTrue(paid.reload().needs_recalculation)
		late.cancel()
		self.assertFalse(paid.reload().needs_recalculation)

	def test_contracts_without_a_wage(self):
		consultant = {"kind": "Consultant"}
		fee = self.hired(None, consultant, items=[self.item("FEE", "Per Month", 100_000_000)])
		self.assertEqual(self.order_of(fee).monthly_pay, 100_000_000)
		with self.refused("has no wage"):
			self.hired(contract=consultant)
		supplied = self.hired(None, {"kind": "Labour Supply"})
		people = terms.people_of_month(COMPANY, PayrollMonth(1470, 2))
		self.assertIn(fee, people)
		self.assertNotIn(supplied, people)

	def test_hourly_and_part_time(self):
		hourly, half_time = {"kind": "Hourly"}, {"kind": "Part Time", "weekly_hours": 22}
		minimum = int(Fraction(MINIMUM) / Fraction(44, 6))  # rounded down
		self.assertFalse(self.order_of(self.hired(minimum + 1, hourly)).monthly_pay)
		with self.refused("below the minimum"):
			self.hired(minimum, hourly)
		half = MINIMUM // 2
		with self.refused("part-time staff"):
			self.hired(half, half_time)
		by_share = dict.fromkeys(
			(
				"part_time_housing",
				"part_time_goods",
				"part_time_marriage",
				"part_time_child",
				"part_time_insurance_floor",
			),
			"By Contracted Share",
		)
		fx.make_policy(COMPANY, START, **by_share)
		self.assertEqual(self.order_of(self.hired(half, half_time)).monthly_pay, 31 * half + ALLOWANCES // 2)

	def test_pay_item_search_without_a_policy(self):
		"""AUDIT L-24: without a policy the search finds nothing and logs no error; the form says why."""
		from frappe.desk.search import search_link

		from iranian_erpnext_hr.iranian_erpnext_hr.doctype.personnel_order import personnel_order

		query = "iranian_erpnext_hr.iranian_erpnext_hr.doctype.personnel_order.personnel_order.order_items"
		before = add_days(fx.FIRST_DAY, -1)  # older than every policy of the tests
		errors = frappe.db.count("Error Log")
		found = search_link("Salary Component", "", query=query, filters={"company": COMPANY, "day": START})
		self.assertTrue(found)
		self.assertEqual(
			search_link("Salary Component", "", query=query, filters={"company": COMPANY, "day": before}), []
		)
		self.assertEqual(search_link("Salary Component", "", query=query, filters={}), [])
		self.assertEqual(frappe.db.count("Error Log"), errors)
		self.assertIsNone(personnel_order.missing_policy(COMPANY, str(START)))
		self.assertIn("Payroll Policy", personnel_order.missing_policy(COMPANY, str(before)))

	def test_wage_of_a_job_group(self):
		frappe.get_doc(
			{
				"doctype": "Job Group Wage",
				"company": COMPANY,
				"effective_from": START,
				"rows": [{"job_group": 1, "wage": 6_000_000}, {"job_group": 5, "wage": 7_500_000}],
			}
		).insert().submit()
		self.assertEqual(self.order_of(self.hired(None, job_group=5)).wage, 7_500_000)
		with self.refused("below 7,500,000"):
			self.hired(7_000_000, job_group=5)
		with self.refused("no wage for the job group 9"):
			self.hired(job_group=9)

	def test_replaced_hrms_documents(self):
		person = self.hired()
		for doctype, date in (
			("Employee Promotion", "promotion_date"),
			("Employee Transfer", "transfer_date"),
		):
			with self.refused("Personnel Order"):
				frappe.get_doc({"doctype": doctype, "employee": person, date: START}).insert()


class TestPersonMonth(OrderTestCase):
	month = PayrollMonth(1470, 2)

	def day(self, number):
		return self.month.start + timedelta(days=number - 1)

	def parts(self, person):
		return PersonMonth(person, self.month).parts()

	def earned(self, person):
		amounts = {}
		for line in calculate(PersonMonth(person, self.month).snapshot()).lines:
			amounts[line.rule] = amounts.get(line.rule, 0) + line.amount
		return amounts

	def test_changes_inside_a_month(self):
		child = {
			"relation": "Child",
			"person_name": "B",
			"birth_date": from_jalali(1452, 2, 21),
			"for_child": 1,
		}
		spouse = {"relation": "Spouse", "person_name": "A", "from_date": self.day(11), "for_marriage": 1}
		person = self.hired(values={"ir_dependants": [spouse, child]})
		fx.make_order(person, "Transfer", effective_from=self.day(16), site=self.line, wage=8_000_000)
		self.assertEqual(
			[
				(
					part.first,
					part.last,
					part.terms.site,
					part.terms.wage,
					part.terms.married,
					part.terms.children,
				)
				for part in self.parts(person)
			],
			[
				(self.day(1), self.day(10), self.site, MINIMUM, False, 1),
				(self.day(11), self.day(15), self.site, MINIMUM, True, 1),
				(self.day(16), self.day(20), self.line, 8_000_000, True, 1),
				(self.day(21), self.day(31), self.line, 8_000_000, True, 0),
			],
		)
		earned = self.earned(person)
		self.assertEqual(earned[m.BASE], 15 * MINIMUM + 16 * 8_000_000)
		self.assertEqual(earned[m.MARRIAGE], round(Fraction(5_000_000 * 21, 31)))
		self.assertEqual(earned[m.CHILD], round(Fraction(3 * MINIMUM * 20, 31)))

	def test_hire_and_exit_inside_a_month(self):
		person = fx.make_employee(COMPANY, "short", joined=self.day(5), left=self.day(20))
		self.assertEqual(
			[(part.first, part.last) for part in self.parts(person)], [(self.day(5), self.day(20))]
		)
		self.assertEqual(self.earned(person)[m.BASE], 16 * MINIMUM)

	def test_no_pay_and_no_insured_days_while_suspended(self):
		person = self.hired()
		fx.make_order(person, "Suspension", effective_from=self.day(11), reason="_Test inquiry")
		fx.make_order(person, "Return to Work", effective_from=self.day(21), wage=MINIMUM)
		self.assertEqual(
			[(part.first, part.last) for part in self.parts(person)],
			[(self.day(1), self.day(10)), (self.day(21), self.day(31))],
		)
		self.assertEqual(self.earned(person)[m.BASE], 21 * MINIMUM)
		snapshot = PersonMonth(person, self.month).snapshot()
		self.assertEqual(sum(entry.days for segment in snapshot.segments for entry in segment.work), 21)

	def test_a_suspension_in_the_insurance_list_follows_the_policy(self):
		"""Design 15.9, R10: no leaving date, or the last day before the suspension."""
		person = self.hired()
		fx.make_order(person, "Suspension", effective_from=self.day(11), reason="_Test inquiry")
		fx.make_order(person, "Return to Work", effective_from=self.day(21), wage=MINIMUM)
		policy = versions.policy_of(COMPANY, self.month)
		facts = People().get(person)
		self.assertIsNone(end_of_work(facts, self.month.start, self.month.end, policy))
		frappe.db.set_value("Payroll Policy", policy, "suspension_leaving", choices.LAST_DAY_BEFORE)
		self.assertEqual(end_of_work(facts, self.month.start, self.month.end, policy), self.day(10))
		self.assertIsNone(end_of_work(facts, self.day(12), self.month.end, policy), "another month")

	def test_new_legal_numbers_inside_a_month(self):
		person = self.hired(9_000_000)
		name = fx.make_parameter_set("Wage", self.day(11), housing=40_000_000).name
		parts = self.parts(person)
		self.assertEqual([part.first for part in parts], [self.day(1), self.day(11)])
		self.assertEqual(parts[1].terms.wage_parameters, name)

	def fixed_term(self):
		"""Somebody whose contract ends on the tenth day, with the order still in force."""
		person = self.person()
		fx.make_contract(person, term="Fixed Term", to_date=self.day(10))
		fx.make_order(person)
		return person

	def test_without_a_contract_there_is_a_note(self):
		month = PersonMonth(self.fixed_term(), self.month)
		self.assertEqual(sum((part.last - part.first).days + 1 for part in month.parts()), 31)
		self.assertEqual(len(month.notes), 1)
		self.assertIn(format_jalali(self.day(11)), month.notes[0])

	def test_another_kind_of_contract_needs_an_order(self):
		person = self.fixed_term()
		fx.make_contract(person, from_date=self.day(11), kind="Part Time", weekly_hours=20)
		with self.refused("needs a new order"):
			self.parts(person)

	def test_a_renewal_needs_no_order(self):
		person = self.fixed_term()
		fx.make_contract(person, from_date=self.day(11), weekly_hours=44)
		month = PersonMonth(person, self.month)
		self.assertEqual((len(month.parts()), month.notes), (1, []))

	def test_relief_of_the_workshop(self):
		person = self.hired()
		workshop = frappe.get_doc(
			"Insurance Workshop", frappe.db.get_value("Payroll Site", self.site, "workshop")
		)
		workshop.append("reliefs", {"kind": "Test", "rate": 50, "from_date": self.month.start})
		workshop.save()
		self.assertEqual(PersonMonth(person, PayrollMonth(1470, 1)).relief_of(workshop.name), 0)
		self.assertEqual(PersonMonth(person, self.month).relief_of(workshop.name), Fraction(1, 2))


class TestOrderRun(OrderTestCase):
	def test_the_formula(self):
		rate, half = Fraction(20, 100), Fraction(1, 2)
		self.assertEqual(raised_wage(10_000_000, rate, 500_000, 7_000_000), 12_500_000)
		self.assertEqual(raised_wage(5_000_000, rate, 500_000, 7_000_000), 7_000_000)
		self.assertEqual(raised_wage(5_000_001, rate, 0, 0), 6_000_001)
		self.assertEqual(raised_wage(5_000_000, rate, 500_000, 7_000_000, share=half), 6_250_000)
		self.assertEqual(raised_wage(0, rate, 0, 7_000_001, share=half), 3_500_001)
		self.assertEqual(raised_wage(1_000_000, rate, 440, 0, hours_in_day=Fraction(44, 6)), 1_200_060)

	def test_a_yearly_raise(self):
		legal = self.new_year()
		low = self.hired()
		items = [
			self.item("JOB", "Per Day", 100_001),
			self.item("TRANSPORT", "Per Month", 5_000_000),
			self.item("HOUSING", "Per Month", 35_000_000),
		]
		high = self.hired(10_000_000, seniority=1_000_000, items=items)
		self.hired(None, {"kind": "Consultant"}, items=[self.item("FEE", "Per Month", 90_000_000)])
		new = fx.make_employee(COMPANY, "new", joined=NEXT_YEAR, hire=False)
		fx.make_contract(new)
		fx.make_order(new, wage=7_000_000)
		raised = dict.fromkeys(("seniority_in_raise", "items_in_raise"), "Raised by the Percentage")
		run = self.raise_run(**raised)
		self.assertEqual((run.raise_rate, run.raise_per_day, run.from_parameters), (20, 500_000, legal.name))
		rows = {row.employee: row for row in run.rows}
		self.assertEqual(set(rows), {low, high})
		self.assertEqual(rows[low].new_wage, 7_150_220)
		self.assertEqual((rows[high].new_wage, rows[high].new_seniority), (12_500_000, 1_200_000))
		self.assertIn(self.items["HOUSING"], rows[high].note)
		rows[low].new_wage = 7_200_000  # a correction by hand
		run.insert().submit()
		order = self.order_of(high, NEXT_YEAR)
		self.assertEqual((order.wage, order.seniority, order.order_run), (12_500_000, 1_200_000, run.name))
		self.assertEqual(
			{row.salary_component: row.amount for row in order.items},
			{self.items["JOB"]: 120_001, self.items["TRANSPORT"]: 5_000_000},
		)
		self.assertEqual(self.order_of(low, NEXT_YEAR).wage, 7_200_000)
		# a second run finds nobody who still needs it
		self.assertFalse(self.raise_run().rows)
		run.reload()
		run.cancel()
		self.assertFalse(frappe.db.exists("Personnel Order", {"order_run": run.name, "docstatus": 1}))
		self.assertEqual(terms.order_on(high, NEXT_YEAR).kind, "Hire")

	def test_all_orders_or_none(self):
		self.new_year()
		good, bad = self.hired(), self.hired()
		run = self.raise_run()
		next(row for row in run.rows if row.employee == bad).new_wage = 6_999_999
		run.insert()
		frappe.db.savepoint("before_submit")
		with self.refused("_Test Worker.*below the minimum"):
			run.submit()
		frappe.db.rollback(save_point="before_submit")
		self.assertEqual(terms.order_on(good, NEXT_YEAR).kind, "Hire")

	def test_rows_that_are_out_of_date(self):
		self.new_year()
		person = self.hired()
		run = self.raise_run().insert()
		fx.make_order(person, "Promotion", effective_from=PayrollMonth(1470, 10).start, wage=8_000_000)
		with self.refused("List the employees again"):
			run.submit()

	def test_questions_have_no_default(self):
		self.new_year()
		with self.refused("Choose first"):
			self.raise_run(seniority_in_raise=None)

	def test_the_table_of_job_groups_decides(self):
		self.new_year()
		person = self.hired(6_000_000, job_group=3)
		frappe.get_doc(
			{
				"doctype": "Job Group Wage",
				"company": COMPANY,
				"effective_from": NEXT_YEAR,
				"rows": [{"job_group": 3, "wage": 8_800_000}],
			}
		).insert().submit()
		self.assertEqual({row.employee: row.new_wage for row in self.raise_run().rows}, {person: 8_800_000})

	def test_seniority_steps(self):
		self.new_year(seniority_per_day=300_000, tiers=[{"job_group": 2, "seniority_per_day": 350_000}])
		joined = from_jalali(1470, 3, 10)
		plain = fx.make_employee(COMPANY, "plain", joined=joined)
		tier = fx.make_employee(COMPANY, "tier", joined=joined, hire=False)
		fx.make_contract(tier)
		fx.make_order(tier, job_group=2, seniority=50_000)
		fx.make_employee(COMPANY, "late", joined=from_jalali(1470, 8, 1))
		raised = {"effective_from": NEXT_YEAR, "wage": 7_200_000}
		fx.make_order(plain, "Yearly Raise", **raised)
		fx.make_order(tier, "Yearly Raise", job_group=2, seniority=60_000, **raised)
		period = {"from_date": NEXT_YEAR, "to_date": PayrollMonth(1471, 6).end}
		run = self.run_of("Seniority Step", **period)
		self.assertEqual(
			{row.employee: (format_jalali(row.effective_from), row.new_seniority) for row in run.rows},
			{plain: ("1471/03/10", 300_000), tier: ("1471/03/10", 410_000)},
		)
		run.insert().submit()
		order = self.order_of(tier, from_jalali(1471, 3, 10))
		self.assertEqual((order.wage, order.seniority, order.kind), (7_200_000, 410_000, "Seniority Step"))
		self.assertFalse(self.run_of("Seniority Step", **period).rows)
		with self.refused("at most one year"):
			self.run_of("Seniority Step", from_date=START, to_date=NEXT_YEAR)

	def test_anniversaries(self):
		def days(joined, first, last):
			found = anniversaries(from_jalali(*joined), from_jalali(*first), from_jalali(*last))
			return [format_jalali(day) for day in found]

		self.assertEqual(days((1403, 5, 2), (1403, 1, 1), (1405, 12, 29)), ["1404/05/02", "1405/05/02"])
		# 1404 has no 30 Esfand, so the year is complete on the next day
		self.assertEqual(days((1403, 12, 30), (1405, 1, 1), (1405, 1, 1)), ["1405/01/01"])

	def test_transfer(self):
		moved, stays = self.hired(6_000_000), self.hired(site=self.line)
		run = self.run_of("Transfer", effective_from=NEXT_YEAR, new_site=self.line)
		self.assertEqual([row.employee for row in run.rows], [moved])
		run.insert().submit()
		order = self.order_of(moved, NEXT_YEAR)
		self.assertEqual((order.site, order.wage, order.staff_category), (self.line, 6_000_000, "Line Staff"))
		self.assertEqual(terms.order_on(stays, NEXT_YEAR).kind, "Hire")

	def test_filters(self):
		self.new_year()
		first, second = self.hired(), self.hired(site=self.line, department=self.department)
		for filters, people in (
			({"site": self.site}, [first]),
			({"site": self.line}, [second]),
			({"department": self.department}, [second]),
			({"contract_kind": "Hourly"}, []),
		):
			self.assertEqual([row.employee for row in self.raise_run(**filters).rows], people, filters)

	def test_200_people(self):
		self.new_year()
		wages = {}
		for number in range(200):
			wage = 6_000_000 + number * 10_000
			wages[self.hired(wage)] = wage
		run = self.raise_run()
		self.assertEqual(len(run.rows), 200)
		run.insert()
		run._submit()  # with more than 50 orders the form does this in the background
		for person, wage in wages.items():
			order = self.order_of(person, NEXT_YEAR)
			new = wage * 12 // 10 + 500_000
			self.assertEqual((order.kind, order.wage, order.docstatus), ("Yearly Raise", new, 1))
			self.assertEqual(order.monthly_pay, 31 * new + 40_000_000 + 22_000_000)


class TestOrderAccess(OrderTestCase):
	def test_who_sees_orders_and_contracts(self):
		own_user = make_user("order worker", "Employee")
		worker = fx.make_employee(COMPANY, "order worker", user=own_user)
		colleague = self.hired()
		foreign = fx.make_employee(PARENT, "order stranger")
		fx.make_order(worker, "Promotion", submit=False, effective_from=NEXT_YEAR)

		def seen(user, doctype):
			with self.set_user(user):
				rows = frappe.get_list(doctype, fields=["employee", "docstatus"], limit=0)
			return {(row.employee, row.docstatus) for row in rows}

		for doctype in ("Personnel Order", "Employment Contract"):
			self.assertEqual(seen(own_user, doctype), {(worker, 1)})
		mine = {(worker, 0), (worker, 1), (colleague, 1)}
		for role in ("Payroll Manager", "HR Manager"):
			user = make_user(f"order {role}", role, company=COMPANY)
			self.assertEqual(seen(user, "Personnel Order"), mine, role)
		self.assertEqual(seen(make_user("order homeless", "Payroll Manager"), "Personnel Order"), set())
		hr_user = make_user("order hr user", "HR User", company=COMPANY)
		self.assertEqual(seen(hr_user, "Employment Contract"), {(worker, 1), (colleague, 1)})
		with self.set_user(hr_user):
			self.assertFalse(frappe.has_permission("Personnel Order"))
		with self.set_user(own_user):
			order = frappe.get_doc("Personnel Order", terms.order_on(foreign, START).name)
			self.assertFalse(order.has_permission("read"))

	def test_a_company_permission_for_another_document_opens_nothing(self):
		self.hired()
		user = make_user("order narrow", "Payroll Manager")
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user,
				"allow": "Company",
				"for_value": PARENT,
				"apply_to_all_doctypes": 0,
				"applicable_for": "Journal Entry",
			}
		).insert()
		with self.set_user(user):
			self.assertFalse(frappe.get_list("Personnel Order"))

	def test_hr_manager_hires_and_payroll_manager_raises(self):
		self.new_year()
		with self.set_user(make_user("hiring hr", "HR Manager", company=COMPANY)):
			person = self.hired()
		with self.set_user(make_user("raising payroll", "Payroll Manager", company=COMPANY)):
			self.raise_run().insert().submit()
		self.assertEqual(terms.order_on(person, NEXT_YEAR).kind, "Yearly Raise")

	def test_prints(self):
		worker = make_user("print worker", "Employee")
		person = fx.make_employee(COMPANY, "print", user=worker)
		contract = frappe.get_last_doc("Employment Contract", {"employee": person})
		hr_user = make_user("print hr user", "HR User", company=COMPANY)
		wage = f"{MINIMUM:,}".translate(PERSIAN)
		for user, doc, shown in (
			(worker, contract, True),
			(worker, self.order_of(person), True),
			(hr_user, contract, False),
		):
			with self.set_user(user):
				html = frappe.get_print(doc.doctype, doc.name, f"{doc.doctype} Persian")
			self.assertEqual(wage in html, shown, (user, doc.doctype))


class TestDiscipline(OrderTestCase):
	"""Design 15.6, 7a: disciplinary records and the check of a dismissal under Article 27."""

	def record(self, person, action="Written Warning", day=None, submit=True, **values):
		day = day or PayrollMonth(1470, 2).start
		doc = frappe.get_doc(
			{
				"doctype": "Disciplinary Record",
				"employee": person,
				"action": action,
				"incident_date": day,
				"issued_on": day,
				"notified_on": day,
				"description": "_Test late",
				**values,
			}
		).insert()
		if submit:
			doc.submit()
		return doc

	def dismissal(self, person, submit=True, **values):
		return fx.make_order(
			person,
			"End",
			submit=submit,
			last_day=PayrollMonth(1470, 3).end,
			**{"end_reason": "Dismissal (Art. 27)", **values},
		)

	def control(self, value, warnings=0):
		frappe.db.set_value(
			"Payroll Company Settings",
			COMPANY,
			{"dismissal_control": value, "warnings_before_dismissal": warnings},
		)

	def test_a_record(self):
		person = self.hired()
		day = PayrollMonth(1470, 2).start
		with self.refused("after the day"):
			self.record(person, incident_date=add_days(day, 3))
		with self.refused("given to the employee"):
			self.record(person, notified_on=None)
		self.record(person, "Verbal Warning", notified_on=None)
		self.assertEqual(frappe.db.get_value("Disciplinary Record", {"employee": person}, "company"), COMPANY)

	def test_a_dismissal_needs_the_warnings_and_the_opinion(self):
		self.control("Refuse", warnings=2)
		person = self.hired()
		self.record(person)
		self.record(person, "Verbal Warning", notified_on=None)
		with self.refused("1 written warnings"):
			self.dismissal(person, dismissal_opinion="_Test council 12")
		self.record(person, "Written Warning Filed", day=PayrollMonth(1470, 3).start)
		with self.refused("Islamic Labour Council"):
			self.dismissal(person)
		end = self.dismissal(person, dismissal_opinion="_Test council 12")
		self.assertEqual(end.docstatus, 1)
		# another reason is not checked, and Warn does not refuse
		self.assertEqual(self.dismissal(self.hired(), end_reason="Resignation").docstatus, 1)
		self.control("Warn", warnings=2)
		self.assertEqual(self.dismissal(self.hired()).docstatus, 1)
		# the settlement takes the reason from the End order
		from iranian_erpnext_hr.iranian_erpnext_hr.doctype.employee_settlement.employee_settlement import (
			reason_of_end,
		)

		self.assertEqual(reason_of_end(person, end.last_day), "Dismissal (Art. 27)")

	def test_the_employee_sees_only_their_own_submitted_records(self):
		own_user = make_user("discipline worker", "Employee")
		worker = fx.make_employee(COMPANY, "discipline worker", user=own_user)
		colleague = self.hired()
		self.record(worker)
		self.record(worker, submit=False, action="Other Action")
		self.record(colleague)
		with self.set_user(own_user):
			rows = frappe.get_list("Disciplinary Record", fields=["employee", "docstatus"], limit=0)
			self.assertEqual({(row.employee, row.docstatus) for row in rows}, {(worker, 1)})
			self.assertFalse(frappe.has_permission("Disciplinary Record", "create"))
		hr_user = make_user("discipline hr user", "HR User", company=COMPANY)
		with self.set_user(hr_user):
			self.assertEqual(len(frappe.get_list("Disciplinary Record", limit=0)), 3)
			self.assertFalse(frappe.has_permission("Disciplinary Record", "create"))
