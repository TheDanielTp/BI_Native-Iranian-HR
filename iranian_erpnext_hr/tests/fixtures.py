"""A synthetic company with Iranian payroll. Nothing created here stays: the test case rolls it back."""

from dataclasses import replace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from rahparvaz.tests.fixtures import ledger_account, make_company

from iranian_erpnext_hr.engine.result import DEDUCTION, EARNING, EMPLOYER, Line, Result
from iranian_erpnext_hr.payroll import calculation, run
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import terms
from iranian_erpnext_hr.snapshot import choices

BASE, HOUSING = "_Test Base Wage", "_Test Housing"
INSURANCE, TAX, EMPLOYER_SHARE = "_Test Insurance", "_Test Salary Tax", "_Test Employer Insurance"
FIRST_DAY = PayrollMonth(1469, 1).start
DAILY_WAGE, HOUSING_AMOUNT = 5_541_850, 30_000_000


class PayrollTestCase(IntegrationTestCase):
	"""Undoes every test on its own. Frappe's class only does that once, after the last test of the class."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# parameter sets are shared by all companies: those of the site must not reach the tests
		frappe.db.set_value("Payroll Parameter Set", {"docstatus": 1}, "docstatus", 2)

	def setUp(self):
		super().setUp()
		frappe.db.savepoint("payroll_test")
		self.addCleanup(self.undo)

	def undo(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="payroll_test")
		frappe.clear_cache()


def make_payroll_company(name, abbr, enabled=True):
	make_company(name, abbr)
	frappe.db.set_value(
		"Company",
		name,
		{
			"default_holiday_list": holiday_list(),
			"default_payroll_payable_account": ledger_account(name, root_type="Liability"),
		},
	)
	if not frappe.db.exists("Payroll Company Settings", name):  # left by a run that was stopped
		frappe.get_doc(
			{"doctype": "Payroll Company Settings", "company": name, "enabled": int(enabled)}
		).insert()
	make_components()
	return name


def make_components():
	"""Pay items whose HRMS switches would change the amounts if HRMS had a say in them."""
	for name, side, switches in (
		(BASE, "Earning", {"depends_on_payment_days": 1}),
		(HOUSING, "Earning", {"do_not_include_in_total": 1}),
		(INSURANCE, "Deduction", {"amount_based_on_formula": 1, "formula": "base * 0.5"}),
		(TAX, "Deduction", {"variable_based_on_taxable_salary": 1, "is_income_tax_component": 1}),
		(EMPLOYER_SHARE, "Employer Contribution", {}),
	):
		if not frappe.db.exists("Salary Component", name):
			frappe.get_doc(
				{
					"doctype": "Salary Component",
					"salary_component": name,
					"salary_component_abbr": "_T" + "".join(word[0] for word in name[6:].split()),
					"type": side,
					**switches,
				}
			).insert()


def holiday_list():
	name = "_Test Payroll Holidays"
	if not frappe.db.exists("Holiday List", name):
		frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": name,
				"from_date": PayrollMonth(1470, 1).start,
				"to_date": PayrollMonth(1471, 12).end,
			}
		).insert()
	return name


def make_employee(company, number, joined=None, left=None, user=None, hire=True, values=None):
	"""Somebody with a contract and a personnel order; with ``hire=False`` only the employee."""
	employee = frappe.get_doc(
		{
			"doctype": "Employee",
			"first_name": f"_Test Worker {number}",
			"company": company,
			"gender": gender(),
			"date_of_birth": "1990-01-01",
			"date_of_joining": joined or PayrollMonth(1470, 1).start,
			"relieving_date": left,
			"status": "Left" if left else "Active",
			"user_id": user,
			"create_user_permission": 0,
			"ir_insurance_periods": [{"status": "Insured", "from_date": FIRST_DAY}],
			"ir_tax_periods": [{"status": "Main Employer", "from_date": FIRST_DAY}],
			**(values or {}),
		}
	).insert()
	if hire:
		make_basis(company)
		make_contract(employee.name)
		make_order(employee.name)
		if left:
			make_order(employee.name, kind="End", last_day=left)
	return employee.name


def make_basis(company):
	"""Parameter sets and a policy that are older than everything in the tests."""
	for subject in PARAMETERS:
		if not frappe.db.exists(
			"Payroll Parameter Set", {"subject": subject, "docstatus": 1, "effective_from": ("<=", FIRST_DAY)}
		):
			make_parameter_set(subject, FIRST_DAY)
	if not frappe.db.exists(
		"Payroll Policy", {"company": company, "docstatus": 1, "effective_from": FIRST_DAY}
	):
		make_policy(company, FIRST_DAY)


def make_site(company, title="Head Office", **values):
	abbr = frappe.get_cached_value("Company", company, "abbr")
	if frappe.db.exists("Payroll Site", f"{title} - {abbr}"):
		return f"{title} - {abbr}"
	if not (workshop := frappe.db.get_value("Insurance Workshop", {"company": company})):
		workshop = (
			frappe.get_doc(
				{
					"doctype": "Insurance Workshop",
					"title": "Workshop",
					"company": company,
					"workshop_code": "1234567890",
				}
			)
			.insert()
			.name
		)
	return (
		frappe.get_doc(
			{
				"doctype": "Payroll Site",
				"title": title,
				"company": company,
				"workshop": workshop,
				"cost_center": frappe.get_cached_value("Company", company, "cost_center"),
				**values,
			}
		)
		.insert()
		.name
	)


def make_contract(employee, submit=True, **values):
	company, joined = frappe.db.get_value("Employee", employee, ["company", "date_of_joining"])
	doc = frappe.get_doc(
		{
			"doctype": "Employment Contract",
			"employee": employee,
			"kind": "Full Time",
			"term": "Permanent",
			"from_date": joined,
			"site": values.get("site") or make_site(company),
			**values,
		}
	).insert()
	if submit:
		doc.submit()
	return doc


def make_order(employee, kind="Hire", submit=True, **values):
	"""An order with the minimum wage, on the last contract."""
	contract = frappe.get_last_doc("Employment Contract", {"employee": employee, "docstatus": 1})
	doc = frappe.get_doc(
		{
			"doctype": "Personnel Order",
			"employee": employee,
			"kind": kind,
			"issued_on": contract.from_date,
			"effective_from": contract.from_date,
			"contract": contract.name,
			"site": contract.site,
			"wage": DAILY_WAGE,
			**values,
		}
	).insert()
	if submit:
		doc.submit()
	return doc


def gender():
	if not frappe.db.exists("Gender", "Male"):
		frappe.get_doc({"doctype": "Gender", "gender": "Male"}).insert()
	return "Male"


def trial_result(days, daily_wage=DAILY_WAGE):
	"""A stand-in for the engine: easy to check by hand, and different from anything HRMS would work out."""
	base = days * daily_wage
	insurable = base + HOUSING_AMOUNT
	return Result(
		(
			Line(EARNING, BASE, base),
			Line(EARNING, HOUSING, HOUSING_AMOUNT),
			Line(DEDUCTION, INSURANCE, insurable * 7 // 100),
			Line(DEDUCTION, TAX, 1_000_001),
			Line(EMPLOYER, EMPLOYER_SHARE, insurable * 23 // 100),
		)
	)


def use_trial_calculation(function=trial_result):
	"""The documents are read as always; only the amounts are the simple ones."""

	def calculate(employee, payroll_month):
		found = original(employee, payroll_month)
		days = sum(work.paid_days for segment in found.snapshot.segments for work in segment.work)
		return replace(found, result=function(days))

	original = calculation.of_month
	return patch.object(calculation, "of_month", calculate)


def make_payroll_entry(company, month, **values):
	return frappe.get_doc(
		{
			"doctype": "Payroll Entry",
			"company": company,
			"posting_date": month.end,
			"payroll_frequency": "Monthly",
			"start_date": month.start,
			"end_date": month.end,
			"currency": "IRR",
			"exchange_rate": 1,
			"cost_center": frappe.get_cached_value("Company", company, "cost_center"),
			"payroll_payable_account": ledger_account(company, root_type="Liability"),
			**values,
		}
	)


def made_up_iban(number):
	"""An Iranian IBAN with the right check digits, of a bank code that does not exist."""
	account = f"999{number:019d}"
	return f"IR{98 - int(account + '182700') % 97:02d}{account}"


def make_user(name, *roles, company=None):
	email = f"_test_{frappe.scrub(name)}@example.com"
	user = frappe.get_doc({"doctype": "User", "email": email, "first_name": name, "send_welcome_email": 0})
	user.insert(ignore_permissions=True)
	user.add_roles(*roles)
	if company:
		frappe.permissions.add_user_permission("Company", company, email)
	return email


def item(code):
	"""The pay item of the standard list with this code."""
	return frappe.db.get_value("Salary Component", {"salary_component_abbr": code})


def make_component(name, side):
	if not frappe.db.exists("Salary Component", name):
		frappe.get_doc(
			{
				"doctype": "Salary Component",
				"salary_component": name,
				"salary_component_abbr": "_T" + "".join(word[0] for word in name[6:].split()) + side[0],
				"type": side,
			}
		).insert()
	return name


def make_deduction_type(company, title, kind, employer=False, **values):
	return (
		frappe.get_doc(
			{
				"doctype": "Payroll Deduction Type",
				"title": title,
				"company": company,
				"kind": kind,
				"deduction_item": make_component(f"_Test {title}", "Deduction"),
				"employer_item": make_component(f"_Test {title} Share", "Employer Contribution")
				if employer
				else None,
				**values,
			}
		)
		.insert()
		.name
	)


def make_plan(employee, kind, from_date, submit=True, **values):
	doc = {"doctype": "Payroll Deduction Plan", "employee": employee, "deduction_type": kind}
	doc = frappe.get_doc({**doc, "from_date": from_date, **values}).insert()
	return doc.submit() if submit else doc


def make_batch(month, *rows, submit=True, **values):
	"""Rows are ``(employee, code of the pay item, amount)``."""
	doc = frappe.get_doc(
		{
			"doctype": "Payroll Item Batch",
			"title": "Test",
			"payroll_month": month.name,
			"mode": "Pay with the Slip",
			"rows": [
				{"employee": employee, "salary_component": item(code) or code, "amount": amount}
				for employee, code, amount in rows
			],
			**values,
		}
	).insert()
	return doc.submit() if submit else doc


# ---- the monthly run


def open_month(company, month):
	return frappe.get_doc({"doctype": "Payroll Month", "company": company, **run.as_fields(month)}).insert()


def bring_balances(month, **values):
	"""Openings of zero for everybody who was employed earlier in the year, if the company begins during a tax year."""
	if month.jalali.month == 1 or run.other(month, -1):
		return
	for employee in terms.people_of_month(month.company, month.jalali):
		if not frappe.db.exists("Payroll Opening Balance", {"employee": employee, "docstatus": 1}):
			make_opening(employee, month.start_date, **values)


def make_opening(employee, from_date, **values):
	doc = {"doctype": "Payroll Opening Balance", "employee": employee, "from_date": from_date, **values}
	return frappe.get_doc(doc).insert().submit()


def attend(month, work=None):
	"""Submit a work summary for every site: full attendance, with changes by employee."""
	for site in sorted({row.site for row in terms.orders_of_month(month.company, month.jalali)}):
		doc = frappe.new_doc("Monthly Work Summary", payroll_month=month.name, site=site)
		doc.list_employees()
		for row in doc.rows:
			row.update((work or {}).get(row.employee, {}))
		doc.insert().submit()


def step(month, name, expected=(), **arguments):
	"""Do one step of the month, and check the problems it lists: one text for each."""
	run.start(month.name, name, **arguments)
	month.reload()
	found = [row.message for row in month.problems]
	assert len(found) == len(expected) and all(
		text in message for text, message in zip(expected, found, strict=True)
	), found
	return month


def approver(company):
	"""Whoever calculates a month may not approve it."""
	email = "_test_second_person@example.com"
	if not frappe.db.exists("User", email):
		make_user("second person", "Payroll Manager")
	if not frappe.db.exists("User Permission", {"user": email, "for_value": company}):
		frappe.permissions.add_user_permission("Company", company, email)
	return email


def approve(month, expected=()):
	previous = frappe.session.user
	frappe.set_user(approver(month.company))
	try:
		return step(month, "approve", expected)
	finally:
		frappe.set_user(previous)


def run_month(company, month, until="Approved", work=None):
	"""Open a month and take it through its steps."""
	doc = open_month(company, month)
	bring_balances(doc)
	attend(doc, work)
	return go_on(doc, until)


def go_on(doc, until="Approved"):
	"""From approved inputs to another status."""
	order = ("Inputs Approved", "Calculated", "Approved", "Closed")
	for status in order[: order.index(until) + 1]:
		if status == "Inputs Approved":
			step(doc, "approve_inputs")
		elif status == "Calculated":
			step(doc, "calculate")
		elif status == "Approved":
			approve(doc)
		else:
			step(doc, "close")
		assert doc.status == status, doc.status
	return doc


def slip_of(month, employee):
	return frappe.get_doc(
		"Salary Slip",
		{
			"company": month.company,
			"start_date": month.start_date,
			"employee": employee,
			"docstatus": ("<", 2),
		},
	)


def record_of(month, employee):
	return frappe.get_doc(
		"Payroll Calculation Record",
		{"salary_slip": slip_of(month, employee).name, "status": ("in", ("Draft", "Active"))},
	)


PARAMETERS = {
	"Wage": {
		"minimum_daily_wage": 5_541_850,
		"child_days": 3,
		"housing": 30_000_000,
		"goods": 22_000_000,
		"marriage": 5_000_000,
		"seniority_per_day": 166_667,
		"eid_days": 60,
		"eid_cap_days": 90,
		# made-up test values; a company enters those of the official text
		"yearly_leave_days": 26,
		"hard_job_leave_days": 30,
	},
	"Social Security": {
		"employee_rate": 7,
		"employer_rate": 20,
		"unemployment_rate": 3,
		"daily_minimum": 5_541_850,
		"daily_maximum": 38_792_950,
	},
	"Salary Tax": {
		"brackets": [
			{"above": above * 1_000_000, "rate": rate}
			for above, rate in ((4800, 10), (9600, 15), (12000, 20), (14400, 25), (16800, 30))
		],
		"eid_twelfths": 1,
		"non_cash_twelfths": 2,
		"other_employer_rate": 10,
	},
}


def make_parameter_set(subject, effective_from, submit=True, **values):
	doc = frappe.get_doc(
		{
			"doctype": "Payroll Parameter Set",
			"subject": subject,
			"effective_from": effective_from,
			"issued_on": effective_from,
			"evidence": "Secondary Source",
			**PARAMETERS[subject],
			**values,
		}
	).insert()
	if submit:
		doc.submit()
	return doc


# one answer to every question; the same choices as tests/cases/common.json
ANSWERS = {
	"esfand_days": "29 Days",
	"part_month": "By Days of the Month",
	"premium_base": "Fixed Wage",
	"shift_base": "Fixed Wage",
	"hours_in_day": "44/6",
	"holiday_work": "With the Premium Below",
	"holiday_premium": 40,
	"holiday_premium_basis": "Test",
	"insurance_rounding": "Nearest",
	"ceiling_shared_by": "Not Used",
	"difference_insured_in": "Not Used",
	"allowances_in_tax": "Taxed",
	"insurance_in_tax": "Deduct All",
	"tax_method": "Each Month Alone",
	"part_month_exemption": "Full Month",
	"difference_taxed_in": "Not Used",
	"part_time_housing": "Not Used",
	"part_time_goods": "Not Used",
	"part_time_marriage": "Not Used",
	"part_time_child": "Not Used",
	"part_time_insurance_floor": "Not Used",
	"severance_base": "Fixed Wage",
	"yearly_severance": "On Account",
	"service_by": "Days ÷ 365",
	"resignation_severance": "Days Below",
	"resignation_days": 30,
	"death_severance": "Not Used",
	"eid_base": "Fixed Wage",
	"leave_pay_base": "Fixed Wage",
	"leave_above_limit": "Is Paid",
	**choices.EARLIER_ANSWERS,
	"decided_by": "Test",
	"basis": "Test",
}


LIST_COLUMNS = {
	"Base Wage": "Continuous Cash Pay",
	"Seniority Base": "Continuous Cash Pay",
	"Housing Allowance": "Continuous Cash Pay",
	"Household Goods": "Continuous Cash Pay",
	"Marriage Allowance": "Continuous Cash Pay",
	"Child Allowance": "Continuous Cash Pay",
	"Overtime": "Overtime",
}


def make_policy(company, effective_from, submit=True, **values):
	"""A policy with the standard items; what they leave open is answered "not insurable" and "taxable"."""
	doc = frappe.get_doc(
		{
			"doctype": "Payroll Policy",
			"company": company,
			"effective_from": effective_from,
			**ANSWERS,
			**values,
		}
	)
	doc.insert()
	doc.add_standard_items()
	for row in doc.items:
		row.insurance = row.insurance or "Not Insurable"
		row.tax = row.tax or "Taxable"
		# made-up columns of the lists; a company chooses its own
		row.insurance_column = row.insurance_column or ("Wage" if row.in_fixed_wage else "Benefits")
		row.tax_column = row.tax_column or LIST_COLUMNS.get(row.rule, "Other Cash Pay")
	doc.save()
	if submit:
		doc.submit()
	return doc
