"""Parameter sets and policies: which one applies, what may be submitted, and that a used one stays as it is."""

from datetime import timedelta
from fractions import Fraction

import frappe
from frappe.exceptions import UpdateAfterSubmitError
from rahparvaz.tests.fixtures import make_jalali_year

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.calculate import calculate
from iranian_erpnext_hr.engine.model import Snapshot
from iranian_erpnext_hr.engine.result import DEDUCTION, EARNING
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.setup import standard_items
from iranian_erpnext_hr.snapshot import choices, messages, versions
from iranian_erpnext_hr.tests import fixtures as fx
from iranian_erpnext_hr.tests import golden

COMPANY, OTHER = "_Test Payroll Versions", "_Test Other Versions"
MONTH = PayrollMonth(1470, 2)
NEW_YEAR = PayrollMonth(1470, 1).start


class TestVersions(fx.PayrollTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		fx.make_payroll_company(COMPANY, "_TPV")
		fx.make_payroll_company(OTHER, "_TOV")
		make_jalali_year("_Test Versions 1470", 1470, [COMPANY, OTHER])

	# ---- which one applies

	def test_the_latest_effective_date_applies(self):
		first = fx.make_parameter_set("Wage", NEW_YEAR)
		change = NEW_YEAR + timedelta(days=45)
		second = fx.make_parameter_set("Wage", change)
		fx.make_parameter_set("Wage", NEW_YEAR + timedelta(days=10), submit=False)
		self.assertEqual(versions.parameter_set_on("Wage", change - timedelta(days=1)), first.name)
		self.assertEqual(versions.parameter_set_on("Wage", change), second.name)
		self.assertEqual(
			versions.parameter_timeline("Wage", MONTH.start, MONTH.end),
			[(NEW_YEAR, first.name), (change, second.name)],
		)
		self.assertEqual(
			versions.parameter_timeline("Wage", change, MONTH.end),
			[(change, second.name)],
			"only what is needed",
		)

	def test_of_two_with_the_same_date_the_one_issued_last_applies(self):
		later = fx.make_parameter_set(
			"Wage", NEW_YEAR, issued_on=NEW_YEAR + timedelta(days=40), housing=40_000_000
		)
		fx.make_parameter_set("Wage", NEW_YEAR)
		self.assertEqual(versions.parameter_set_on("Wage", NEW_YEAR), later.name)

	def test_nothing_applies_before_the_first_one(self):
		fx.make_parameter_set("Salary Tax", NEW_YEAR)
		with self.assertRaises(frappe.ValidationError):
			versions.parameter_set_on("Salary Tax", NEW_YEAR - timedelta(days=20_000))

	def test_policy_of_a_month(self):
		first = fx.make_policy(COMPANY, NEW_YEAR)
		second = fx.make_policy(COMPANY, PayrollMonth(1470, 4).start, esfand_days="30 Days")
		fx.make_policy(OTHER, MONTH.start)
		self.assertEqual(versions.policy_of(COMPANY, PayrollMonth(1470, 3)), first.name)
		self.assertEqual(versions.policy_of(COMPANY, PayrollMonth(1470, 4)), second.name)
		with self.assertRaises(frappe.ValidationError):
			versions.policy_of(OTHER, PayrollMonth(1470, 1))

	# ---- what may be submitted

	def test_numbers_of_a_parameter_set(self):
		for subject, wrong in (
			("Wage", {"housing": 0}),
			("Wage", {"housing": 0.5}),
			("Wage", {"housing": -1}),
			("Wage", {"evidence": ""}),
			("Social Security", {"employee_rate": 101}),
			("Social Security", {"daily_minimum": 40_000_000}),
			("Salary Tax", {"brackets": []}),
			("Salary Tax", {"brackets": [{"above": 2, "rate": 10}, {"above": 1, "rate": 15}]}),
			("Salary Tax", {"eid_twelfths": 13}),
		):
			with self.subTest(f"{subject} {wrong}"), self.assertRaises(frappe.ValidationError):
				fx.make_parameter_set(subject, NEW_YEAR, **wrong)

	def test_values_of_another_subject_are_dropped(self):
		doc = fx.make_parameter_set("Wage", NEW_YEAR, employee_rate=7, brackets=[{"above": 1, "rate": 10}])
		self.assertEqual((doc.employee_rate, doc.brackets), (0, []))

	def test_rates_stay_exact(self):
		doc = fx.make_parameter_set("Social Security", NEW_YEAR, employee_rate=7.15, employer_rate=22.5)
		read = versions.insurance_parameters(doc.name)
		self.assertEqual(
			(read.employee_rate, read.employer_rate), (Fraction(715, 10000), Fraction(225, 1000))
		)

	def test_every_question_needs_an_answer(self):
		for field in choices.QUESTIONS:
			doc = fx.make_policy(COMPANY, NEW_YEAR, submit=False)
			doc.set(field, "")
			doc.save()
			with (
				self.subTest(field),
				self.assertRaisesRegex(
					frappe.ValidationError, frappe.utils.escape_html(doc.meta.get_label(field))
				),
			):
				doc.submit()
			frappe.db.rollback(save_point="payroll_test")
			frappe.db.savepoint("payroll_test")

	def test_unanswered_questions_are_named_exactly(self):
		doc = fx.make_policy(COMPANY, NEW_YEAR, submit=False)
		doc.part_time_housing = doc.basis = doc.items[3].tax = ""
		self.assertEqual(
			doc.unanswered(),
			[
				"Part-Time Staff: Housing Allowance",
				"Basis of the Choices",
				f"{doc.items[3].salary_component}: Tax",
			],
		)

	def test_no_answer_is_preselected(self):
		doc = frappe.new_doc("Payroll Policy")
		self.assertEqual([field for field in choices.QUESTIONS if doc.get(field)], [])

	def test_form_and_engine_have_the_same_options(self):
		def options(doctype, field):
			return frappe.get_meta(doctype).get_field(field).options.strip().split("\n")

		for field, values in choices.QUESTIONS.items():
			self.assertEqual(options("Payroll Policy", field), list(values), field)
		for field, values in (
			("rule", choices.RULES),
			("insurance", choices.INSURANCE),
			("tax", choices.TAX),
			("part_month", choices.PART_MONTH),
		):
			self.assertEqual(options("Payroll Policy Item", field), list(values), field)
		self.assertCountEqual(choices.RULES.values(), m.RULES)

	def test_open_items_stay_open(self):
		doc = frappe.get_doc(
			{"doctype": "Payroll Policy", "company": COMPANY, "effective_from": NEW_YEAR}
		).insert()
		frappe.clear_messages()
		doc.add_standard_items()
		self.assertEqual(frappe.get_message_log(), [], "no warnings of HRMS about accounts")
		doc.add_standard_items()
		doc.save()
		self.assertEqual(len(doc.items), len(standard_items.ITEMS), "the second time adds nothing")
		codes = {
			frappe.db.get_value("Salary Component", row.salary_component, "salary_component_abbr"): row
			for row in doc.items
		}
		self.assertEqual(
			[codes[code].tax for code in ("HOUSING", "GOODS", "MARRIAGE", "CHILD", "MISSION")], [""] * 5
		)
		self.assertEqual(
			[
				codes[code].insurance
				for code in ("TRANSPORT", "MEAL", "PRODUCTIVITY", "BONUS", "INKIND", "FEE")
			],
			[""] * 6,
		)

	def test_rules_of_the_engine_apply_to_the_policy(self):
		doc = fx.make_policy(COMPANY, NEW_YEAR, submit=False)
		next(row for row in doc.items if row.rule == "Overtime").in_total_wage = 1
		with self.assertRaisesRegex(frappe.ValidationError, "worked out from them"):
			doc.submit()

	def test_a_rule_needs_the_right_type_of_component(self):
		doc = fx.make_policy(COMPANY, NEW_YEAR, submit=False)
		next(row for row in doc.items if row.rule == "Salary Tax").salary_component = fx.BASE
		with self.assertRaisesRegex(frappe.ValidationError, "needs a pay item of the type"):
			doc.save()

	def test_a_policy_starts_with_a_month(self):
		with self.assertRaises(frappe.ValidationError):
			fx.make_policy(COMPANY, NEW_YEAR + timedelta(days=1))

	# ---- a used version stays

	def test_a_submitted_version_cannot_be_edited(self):
		parameters, policy = fx.make_parameter_set("Wage", NEW_YEAR), fx.make_policy(COMPANY, NEW_YEAR)
		parameters.housing = 1
		policy.tax_method = "Year to Date"
		for doc in (parameters, policy):
			with self.assertRaises(UpdateAfterSubmitError):
				doc.save()

	def test_a_used_version_cannot_be_cancelled(self):
		used = [fx.make_parameter_set(subject, NEW_YEAR) for subject in fx.PARAMETERS]
		used.append(fx.make_policy(COMPANY, NEW_YEAR))
		unused = [
			fx.make_parameter_set("Wage", PayrollMonth(1470, 3).start),
			fx.make_policy(COMPANY, PayrollMonth(1470, 3).start),
			fx.make_policy(OTHER, NEW_YEAR),
		]
		fx.make_employee(COMPANY, "versions")
		self.pay(MONTH)
		newer = [fx.make_parameter_set("Wage", NEW_YEAR), fx.make_policy(COMPANY, NEW_YEAR)]
		for doc in used:
			with (
				self.subTest(doc.name),
				self.assertRaisesRegex(frappe.ValidationError, "cannot be cancelled"),
			):
				frappe.get_doc(doc.doctype, doc.name).cancel()
		for doc in (*unused, *newer):
			frappe.get_doc(doc.doctype, doc.name).cancel()

	def test_a_version_that_applies_backwards_names_the_months(self):
		fx.make_employee(COMPANY, "backwards")
		self.pay(MONTH)
		frappe.clear_messages()
		fx.make_parameter_set("Wage", NEW_YEAR)
		shown = " ".join(str(message) for message in frappe.get_message_log())
		self.assertIn("_TPV-1470-02", shown)

	def pay(self, month):
		fx.run_month(COMPANY, month)

	# ---- from the documents to the amounts

	def test_example_1_from_the_documents(self):
		names = {subject: fx.make_parameter_set(subject, NEW_YEAR).name for subject in fx.PARAMETERS}
		policy = versions.policy(fx.make_policy(COMPANY, NEW_YEAR))
		# transport, bonuses and the like do not occur in the example, so their open answers do not matter
		work = m.Work(site="A", workshop="W", days=31, overtime_minutes=20 * 60)
		snapshot = m.Snapshot(
			year=MONTH.year,
			month=MONTH.month,
			days=MONTH.days,
			policy=policy,
			wage_parameters={"P": versions.wage_parameters(names["Wage"])},
			insurance_parameters={"P": versions.insurance_parameters(names["Social Security"])},
			tax_parameters=versions.tax_parameters(names["Salary Tax"]),
			segments=(m.Segment(1, 31, "P", "P", (work,), m.DAILY, 5_541_850, 166_667, (), True, 2),),
			workshops={"W": m.Workshop()},
		)
		result = calculate(snapshot)
		self.assertEqual(result.net, 271_108_070)
		self.assertEqual(result.by_item(EARNING)["اضافه‌کاری"], 21_796_156)
		self.assertEqual(result.by_item(DEDUCTION), {"بیمه سهم کارمند": 17_903_213})

	def test_messages_use_the_words_of_the_form(self):
		message = "The policy says that this is not used, but it is needed: {0}."
		self.assertIn("Hours in a Day", messages.text(message, "hours_in_day"))
		self.assertIn(
			"Marriage Allowance", messages.text("The policy has no pay item for the rule {0}.", "marriage")
		)

	def test_amounts_have_separators_and_years_do_not(self):
		self.assertEqual(
			messages.text("{0}/{1} is not an earlier month.", 1405, 2), "1405/2 is not an earlier month."
		)
		self.assertIn(
			"5,000,000",
			messages.text("The wage in the order is {0}, below the minimum of {1}.", 5_000_000, 6_000_000),
		)

	def test_messages_and_explanations_in_persian(self):
		example = calculate(Snapshot.from_dict(golden.snapshot_of({}, golden.common())))
		self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)
		frappe.local.lang = "fa"
		message = messages.text("The policy has no pay item for the rule {0}.", "marriage")
		self.assertEqual(message, "سیاست برای قاعده حق تأهل قلم حقوقی ندارد.")
		for line in example.lines:
			self.assertNotRegex(messages.explanation(line), "[A-Za-z]{3}", line.rule)

	# ---- who may do what

	def test_permissions(self):
		from iranian_erpnext_hr.tests.fixtures import make_user

		mine, theirs = fx.make_policy(COMPANY, NEW_YEAR), fx.make_policy(OTHER, NEW_YEAR)
		manager = make_user("versions manager", "Payroll Manager", company=COMPANY)
		clerk = make_user("versions user", "Payroll User", company=COMPANY)
		nowhere = make_user("versions nowhere", "Payroll Manager")
		hr = make_user("versions hr", "HR Manager", "HR User", company=COMPANY)
		for user in (manager, clerk):
			with self.set_user(user):
				self.assertEqual(frappe.get_list("Payroll Policy", pluck="name"), [mine.name])
				self.assertFalse(frappe.get_doc("Payroll Policy", theirs.name).has_permission("read"))
		with self.set_user(manager):
			fx.make_policy(COMPANY, PayrollMonth(1470, 5).start)
			fx.make_parameter_set("Wage", NEW_YEAR)
		for user, doctype in ((clerk, "Payroll Policy"), (clerk, "Payroll Parameter Set")):
			with self.set_user(user):
				self.assertTrue(frappe.has_permission(doctype, "read"))
				for right in ("write", "create", "submit", "cancel"):
					self.assertFalse(frappe.has_permission(doctype, right), (doctype, right))
		with self.set_user(nowhere):
			self.assertEqual(frappe.get_list("Payroll Policy", pluck="name"), [])
		with self.set_user(hr):
			for doctype in ("Payroll Policy", "Payroll Parameter Set"):
				self.assertFalse(frappe.has_permission(doctype, "read"), doctype)
