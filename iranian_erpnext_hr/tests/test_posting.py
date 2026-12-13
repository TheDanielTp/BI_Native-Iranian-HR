"""Payroll in the ledger: the posting of a month, payments, remittances (design 9).

Whatever the vouchers say must equal the approved calculation records, by site, pay item and payee.
"""

from contextlib import nullcontext
from unittest.mock import patch

import frappe
from frappe.utils import add_days
from rahparvaz.tests.fixtures import make_jalali_year

from iranian_erpnext_hr.hrms_adapter import slips
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.posting import draft, owed
from iranian_erpnext_hr.posting import vouchers as v
from iranian_erpnext_hr.records import ACTIVE, RECORD
from iranian_erpnext_hr.tests import fixtures as fx

COMPANY, ABBR = "_Test Payroll Posting", "_TPP"
MONTH = PayrollMonth(1470, 1)
INSURANCE_RULES = ("insurance_employee", "insurance_employer", "insurance_unemployment")


def make_account(name, root_type, account_type=None):
	full = f"_Test {name} - {ABBR}"
	if not frappe.db.exists("Account", full):
		parent = frappe.db.get_value(
			"Account", {"company": COMPANY, "is_group": 1, "root_type": root_type}, order_by="lft asc"
		)
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": f"_Test {name}",
				"company": COMPANY,
				"parent_account": parent,
				"account_type": account_type,
				"account_currency": "IRR",
			}
		).insert()
	return full


def make_supplier(name):
	if not frappe.db.exists("Supplier", name):
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": name,
				"supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}),
			}
		).insert()
	return name


class PostingCase(fx.PayrollTestCase):
	"""A posted company with four people on two sites; also used by the tests of the lists."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		fx.make_payroll_company(COMPANY, ABBR)
		make_jalali_year(f"_Test {ABBR} 1470", 1470, [COMPANY])
		fx.make_basis(COMPANY)
		frappe.db.set_value("Payroll Company Settings", COMPANY, "live_from", MONTH.start)
		cls.accounts = a = frappe._dict(
			wages=make_account("Wages", "Expense", "Expense Account"),
			premiums=make_account("Overtime and Allowances", "Expense", "Expense Account"),
			employer=make_account("Employer Insurance", "Expense", "Expense Account"),
			plans=make_account("Employer Share of Plans", "Expense", "Expense Account"),
			payable=make_account("Wages Payable", "Liability", "Payable"),
			insurance=make_account("Insurance Payable", "Liability"),
			tax=make_account("Tax Payable", "Liability", "Tax"),
			deductions=make_account("Deductions Payable", "Liability", "Payable"),
			loans=make_account("Employee Loans", "Asset", "Receivable"),
			advances=make_account("Advances", "Asset", "Receivable"),
			rounding=make_account("Net Pay Rounding", "Liability"),
			bank=make_account("Payroll Bank", "Asset", "Bank"),
		)
		cls.fund = make_supplier("_Test Payroll Savings Fund")
		cls.account_set = (
			frappe.get_doc(
				{
					"doctype": "Payroll Account Set",
					"title": "_Test Company Accounts",
					"company": COMPANY,
					"wages_payable": a.payable,
					"rounding_account": a.rounding,
					"rows": [
						{"purpose": "Wages and Salaries", "expense_account": a.wages},
						{"purpose": "Overtime, Shifts and Holidays", "expense_account": a.premiums},
						{"purpose": "Statutory Allowances", "expense_account": a.premiums},
						{"purpose": "Benefits", "expense_account": a.premiums},
						{"purpose": "Employer Insurance", "expense_account": a.employer},
						{"purpose": "Employer Share of Plans", "expense_account": a.plans},
						{"purpose": "Insurance Payable", "liability_account": a.insurance},
						{"purpose": "Tax Payable", "liability_account": a.tax},
						{"purpose": "Deductions Payable", "liability_account": a.deductions},
						{"purpose": "Employee Loans", "liability_account": a.loans},
						{"purpose": "Advances", "liability_account": a.advances},
					],
				}
			)
			.insert()
			.name
		)
		frappe.db.set_value("Payroll Company Settings", COMPANY, "default_account_set", cls.account_set)
		# a second site with its own cost center
		cls.cost_center = (
			frappe.get_doc(
				{
					"doctype": "Cost Center",
					"cost_center_name": "_Test Workshop B",
					"company": COMPANY,
					"parent_cost_center": frappe.db.get_value(
						"Cost Center", {"company": COMPANY, "is_group": 1}, order_by="lft asc"
					),
				}
			)
			.insert()
			.name
		)
		cls.head = fx.make_site(COMPANY)
		cls.other = fx.make_site(COMPANY, "Site B", cost_center=cls.cost_center)
		# two of them earn enough to pay income tax
		cls.employees = []
		for number, site, wage in (
			(0, cls.head, 20_000_000),
			(1, cls.head, 15_000_000),
			(2, cls.head, None),
			(3, cls.other, None),
		):
			employee = fx.make_employee(COMPANY, number, hire=False)
			fx.make_contract(employee, site=site)
			fx.make_order(employee, wage=wage or fx.DAILY_WAGE)
			cls.employees.append(employee)
		savings = fx.make_deduction_type(
			COMPANY, "Posting Fund", "Savings or Insurance", employer=True, payee=cls.fund
		)
		loans = fx.make_deduction_type(COMPANY, "Posting Loan", "Loan")
		cls.advance_type = fx.make_deduction_type(COMPANY, "Posting Advance", "Advance")
		for employee in cls.employees[:2]:
			fx.make_plan(
				employee, savings, MONTH.start, amount=2_000_000, employer_rule="Same as the Employee"
			)
		fx.make_plan(cls.employees[3], loans, MONTH.start, amount=5_000_000, total=50_000_000)

	# ---- helpers

	def posted(self, **patches):
		month = fx.run_month(COMPANY, MONTH)
		posting = frappe.get_doc("Payroll Posting", draft.find(slips.entry_of(month), 0))
		with patch.multiple(v, **patches) if patches else nullcontext():
			posting.submit()
		month.reload()
		self.assertEqual(month.status, "Posted")
		return month, posting

	def lines(self, rules=None, side=None):
		"""[(site, employee, item, rule, side, amount)] of the month's active records."""
		found = frappe.db.sql(
			"""select coalesce(line.site, record.site) site, record.employee, line.salary_component item,
			line.rule, line.side, line.amount, line.reference
			from `tabPayroll Calculation Line` line join `tabPayroll Calculation Record` record on record.name = line.parent
			where record.company = %s and record.status = %s and record.salary_slip is not null""",
			(COMPANY, ACTIVE),
			as_dict=True,
		)
		return [
			line
			for line in found
			if (rules is None or line.rule in rules) and (side is None or line.side in side)
		]

	def balance(self, account, party=None, cost_center=None):
		"""Credit less debit of the account, of submitted vouchers."""
		filters = {"account": account, "is_cancelled": 0, "company": COMPANY}
		if party:
			filters["party"] = party
		if cost_center:
			filters["cost_center"] = cost_center
		rows = frappe.get_all("GL Entry", filters, ["credit", "debit"])
		return int(sum(row.credit - row.debit for row in rows))

	def net(self, employee):
		return int(frappe.db.get_value(RECORD, {"employee": employee, "status": ACTIVE}, "net_pay"))

	def assert_nothing_in_the_ledger(self):
		self.assertFalse(frappe.db.exists("GL Entry", {"company": COMPANY, "is_cancelled": 0}))

	def payment(self, kind="Wages", rows=None, submit=True, **values):
		doc = frappe.get_doc(
			{
				"doctype": "Payroll Payment",
				"company": COMPANY,
				"kind": kind,
				"payroll_month": values.pop("payroll_month", None)
				or frappe.db.get_value("Payroll Month", {"company": COMPANY, "start_date": MONTH.start}),
				"payment_date": MONTH.end,
				"paid_from": self.accounts.bank,
				"method": "By Hand",
				"rows": rows or [],
				**values,
			}
		).insert()
		if rows is None:
			doc.list_people()
		if submit:
			doc.submit()
		return doc

	def remittance(self, kind, **values):
		return (
			frappe.get_doc(
				{
					"doctype": "Payroll Remittance",
					"company": COMPANY,
					"payee_kind": kind,
					"payroll_month": frappe.db.get_value(
						"Payroll Month", {"company": COMPANY, "start_date": MONTH.start}
					),
					"payment_date": MONTH.end,
					"paid_from": self.accounts.bank,
					**values,
				}
			)
			.insert()
			.submit()
		)


class TestPosting(PostingCase):
	# ---- the posting

	def test_ledger_equals_payroll(self):
		a = self.accounts
		_month, posting = self.posted()
		self.assertFalse(posting.problems)
		self.assertEqual(len(posting.vouchers), 1)
		self.assertEqual(posting.total_debit, posting.total_credit)
		head = frappe.get_cached_value("Payroll Site", self.head, "cost_center")
		# cost by site: everything earned and everything the employer pays on it
		for site, cost_center in ((self.head, head), (self.other, self.cost_center)):
			cost = sum(line.amount for line in self.lines(side=("Earning", "Employer")) if line.site == site)
			ledger = sum(
				-self.balance(account, cost_center=cost_center)
				for account in (a.wages, a.premiums, a.employer, a.plans)
			)
			self.assertEqual(ledger, cost, site)
		# by item
		base = sum(line.amount for line in self.lines(rules=("base", "seniority", "difference")))
		self.assertEqual(-self.balance(a.wages), base)
		self.assertEqual(
			self.balance(a.insurance), sum(line.amount for line in self.lines(rules=INSURANCE_RULES))
		)
		tax = sum(line.amount for line in self.lines(rules=("tax",)))
		self.assertTrue(tax)
		self.assertEqual(self.balance(a.tax), tax)
		# by payee
		fund = sum(
			line.amount for line in self.lines(rules=("deduction", "employer_share")) if "Fund" in line.item
		)
		self.assertTrue(fund)
		self.assertEqual(self.balance(a.deductions, party=self.fund), fund)
		loan = sum(line.amount for line in self.lines(rules=("deduction",)) if "Loan" in line.item)
		self.assertEqual(-self.balance(a.loans, party=self.employees[3]), -loan)
		# by person
		for employee in self.employees:
			self.assertEqual(self.balance(a.payable, party=employee), self.net(employee))
		# the report of the cost by site equals the ledger
		from iranian_erpnext_hr.iranian_erpnext_hr.report.payroll_cost_by_site import payroll_cost_by_site

		_columns, rows, _message, _chart, summary = payroll_cost_by_site.execute(
			{"payroll_posting": posting.name}
		)
		self.assertTrue(all(row["account"] for row in rows))
		self.assertEqual([part["value"] for part in summary][2], 0)
		self.assertEqual(
			summary[0]["value"], sum(line.amount for line in self.lines(side=("Earning", "Employer")))
		)
		# a payroll voucher is cancelled only with its posting
		entry = frappe.get_doc("Journal Entry", posting.vouchers[0].journal_entry)
		self.assertEqual(entry.ir_payroll_document, posting.name)
		with self.assertRaises(frappe.ValidationError):
			entry.cancel()
		posting.cancel()
		self.assertEqual(frappe.db.get_value("Journal Entry", entry.name, "docstatus"), 2)
		self.assertEqual(frappe.db.get_value("Payroll Month", posting.payroll_month, "status"), "Approved")
		self.assertEqual(self.balance(a.payable), 0)

	def test_vouchers_of_ninety_rows_or_less_that_balance(self):
		_month, posting = self.posted(MAX_ROWS=8)
		self.assertGreater(len(posting.vouchers), 1)
		for row in posting.vouchers:
			entry = frappe.get_doc("Journal Entry", row.journal_entry)
			self.assertLessEqual(len(entry.accounts), 8)
			self.assertEqual(entry.total_debit, entry.total_credit)
		self.assertEqual(sum(row.total for row in posting.vouchers), posting.total_debit)

	def test_a_wrong_account_changes_nothing(self):
		month = fx.run_month(COMPANY, MONTH)
		posting = frappe.get_doc("Payroll Posting", draft.find(slips.entry_of(month), 0))
		# a disabled account is only refused by ERPNext, in the voucher that uses it: the last of several
		frappe.db.set_value("Account", self.accounts.tax, "disabled", 1)
		with patch.object(v, "MAX_ROWS", 8):
			self.assertFalse(posting.check())
			self.assertTrue(any("Voucher" in row.message for row in posting.problems), posting.problems)
			self.assert_nothing_in_the_ledger()
			posting.reload()
			with self.assertRaises(frappe.ValidationError):
				posting.submit()
		self.assert_nothing_in_the_ledger()
		self.assertFalse(frappe.db.exists("Journal Entry", {"company": COMPANY, "docstatus": ("<", 2)}))
		self.assertEqual(frappe.db.get_value("Payroll Month", month.name, "status"), "Approved")
		self.assertEqual(frappe.db.get_value("Payroll Posting", posting.name, "docstatus"), 0)

	def test_an_item_without_an_account_is_named(self):
		account_set = frappe.get_doc("Payroll Account Set", self.account_set)
		account_set.rows = [row for row in account_set.rows if row.purpose != "Tax Payable"]
		account_set.save()
		month = fx.run_month(COMPANY, MONTH)
		posting = frappe.get_doc("Payroll Posting", draft.find(slips.entry_of(month), 0))
		self.assertFalse(posting.check())
		self.assertEqual(len(posting.problems), 1, [row.message for row in posting.problems])
		self.assertIn("credit account", posting.problems[0].message)
		with self.assertRaises(frappe.ValidationError):
			posting.submit()
		self.assert_nothing_in_the_ledger()

	def test_a_site_with_its_own_accounts(self):
		own = frappe.copy_doc(frappe.get_doc("Payroll Account Set", self.account_set))
		own.title = "_Test Site B Accounts"
		own.rows = [row for row in own.rows if row.purpose == "Wages and Salaries"]
		own.rows[0].expense_account = self.accounts.premiums
		own.insert()
		frappe.db.set_value("Payroll Site", self.other, "account_set", own.name)
		self.posted()
		# the base wage of Site B goes to the site's own account; everything else falls back to the company's set
		base_b = sum(
			line.amount for line in self.lines(rules=("base", "seniority")) if line.site == self.other
		)
		self.assertTrue(base_b)
		self.assertEqual(-self.balance(self.accounts.wages, cost_center=self.cost_center), 0)
		self.assertGreaterEqual(-self.balance(self.accounts.premiums, cost_center=self.cost_center), base_b)

	def test_tafsili_of_the_person_on_a_cost_account(self):
		"""The company's own Tafsili rules ask for the person on the wage account, which takes no party."""
		from rahparvaz.tafsili import completion
		from rahparvaz.tafsili import layers as rules

		group = frappe.get_doc(
			{
				"doctype": "Tafsili Group",
				"company": COMPANY,
				"group_code": "9301",
				"group_title": "_Test personnel",
				"masters": [{"master_doctype": "Employee"}],
			}
		).insert()
		directory = completion.DbDirectory()
		for number, employee in enumerate(self.employees, start=1):
			if not directory.leaf_of(group.name, "Employee", employee):
				leaf = frappe.get_doc(
					{
						"doctype": "Tafsili Leaf",
						"company": COMPANY,
						"tafsili_group": group.name,
						"leaf_code": str(number),
						"leaf_title": employee,
						"references": [{"reference_doctype": "Employee", "reference_name": employee}],
					}
				)
				leaf.insert()
		account = frappe.get_doc("Account", self.accounts.wages)
		account.append("tafsili_layers", {"layer_number": 1, "mandatory": 1})
		account.append(
			"tafsili_targets", {"layer_number": 1, "tafsili_group": group.name, "leaf_scope": rules.ALL}
		)
		account.save()
		self.addCleanup(rules.clear_cache)  # kept per request: it would outlive the rollback
		self.posted()
		entries = frappe.get_all(
			"GL Entry",
			{"account": self.accounts.wages, "is_cancelled": 0},
			["tafsili_1", "debit", "credit"],
		)
		by_leaf = {}
		for entry in entries:
			by_leaf[entry.tafsili_1] = by_leaf.get(entry.tafsili_1, 0) + int(entry.debit - entry.credit)
		for employee in self.employees:
			leaf = completion.DbDirectory().leaf_of(group.name, "Employee", employee)
			earned = sum(
				line.amount
				for line in self.lines(rules=("base", "seniority", "difference"))
				if line.employee == employee
			)
			self.assertEqual(by_leaf.get(leaf), earned, employee)

	def test_trial_months_are_not_posted(self):
		frappe.db.set_value("Payroll Company Settings", COMPANY, "live_from", add_days(MONTH.end, 1))
		month = fx.run_month(COMPANY, MONTH)
		posting = frappe.get_doc("Payroll Posting", draft.find(slips.entry_of(month), 0))
		with self.assertRaises(frappe.ValidationError):
			posting.submit()
		self.assert_nothing_in_the_ledger()

	# ---- payments

	def test_three_partial_payments(self):
		a = self.accounts
		self.posted()
		first = self.payment(method="A Percentage", percent=50)
		self.assertEqual(len(first.rows), 4)
		for row in first.rows:
			self.assertEqual(row.amount, self.net(row.employee) // 2)
		self.assert_owed_equals_the_ledger(
			sum(self.net(employee) for employee in self.employees) - first.total
		)
		second = self.payment(method="An Amount per Person", amount=1_000_000)
		self.assertEqual({row.amount for row in second.rows}, {1_000_000})
		third = self.payment(method="All Owed")
		for employee in self.employees:
			self.assertEqual(self.balance(a.payable, party=employee), 0)
			paid = sum(
				row.amount for doc in (first, second, third) for row in doc.rows if row.employee == employee
			)
			self.assertEqual(paid, self.net(employee))
		self.assertEqual(self.balance(a.bank), sum(self.net(employee) for employee in self.employees))
		self.assertFalse(any(row.owed for row in owed.owed(COMPANY).values()))
		# nobody is paid more than is owed
		with self.assertRaises(frappe.ValidationError):
			self.payment(rows=[{"employee": self.employees[0], "amount": 1}])
		# the posting stays while there are payments
		posting = frappe.get_doc("Payroll Posting", {"payroll_month": first.payroll_month, "docstatus": 1})
		with self.assertRaises(frappe.ValidationError):
			posting.cancel()
		self.assert_owed_equals_the_ledger(0)
		# a transfer comes back: it is owed again
		returned = third.rows[0]
		third.return_rows([returned.name])
		self.assertEqual(self.balance(a.payable, party=returned.employee), returned.amount)
		self.assert_owed_equals_the_ledger(returned.amount)
		again = self.payment(method="All Owed")
		self.assertEqual(
			[(row.employee, row.amount) for row in again.rows], [(returned.employee, returned.amount)]
		)
		# cancelling a payment makes it owed again
		again.cancel()
		self.assertEqual(self.balance(a.payable, party=returned.employee), returned.amount)

	def assert_owed_equals_the_ledger(self, expected):
		from iranian_erpnext_hr.iranian_erpnext_hr.report.unpaid_wages import unpaid_wages

		_columns, rows, _message, _chart, summary = unpaid_wages.execute({"company": COMPANY, "only_owed": 1})
		self.assertEqual(sum(row["owed"] for row in rows), expected)
		self.assertEqual([part["value"] for part in summary], [expected, expected, 0])

	def test_wages_of_a_month_that_is_not_posted(self):
		month = fx.run_month(COMPANY, MONTH)
		with self.assertRaises(frappe.ValidationError):
			self.payment(rows=[{"employee": self.employees[0], "amount": 1}])
		# a month closed as a trial was paid by the other system: nothing of it is owed here
		frappe.db.set_value("Payroll Company Settings", COMPANY, "live_from", None)
		fx.step(month, "close")
		self.assertEqual(month.status, "Closed")
		self.assertFalse(owed.owed(COMPANY))

	def test_a_changed_sheba_needs_somebody_else(self):
		self.posted()
		employee = frappe.get_doc("Employee", self.employees[0])
		employee.iban = fx.made_up_iban(77)
		employee.save(ignore_version=False)  # tests keep no versions unless asked
		doc = self.payment(rows=[{"employee": employee.name, "amount": 1_000}], submit=False)
		self.assertTrue(doc.rows[0].sheba_changed)
		self.assertEqual(doc.rows[0].sheba_changed_by, frappe.session.user)
		with self.assertRaises(frappe.ValidationError):
			doc.submit()

	def test_an_advance_is_deducted_from_the_month(self):
		a = self.accounts
		frappe.db.set_value("Payroll Company Settings", COMPANY, "advance_type", self.advance_type)
		month = fx.open_month(COMPANY, MONTH)
		advance = self.payment(
			"Advance",
			rows=[{"employee": self.employees[1], "amount": 3_000_000}],
			payroll_month=month.name,
		)
		self.assertEqual(-self.balance(a.advances, party=self.employees[1]), 3_000_000)
		plan = frappe.get_doc("Payroll Deduction Plan", advance.rows[0].plan)
		self.assertEqual((plan.total, plan.amount, plan.docstatus), (3_000_000, 3_000_000, 1))
		fx.bring_balances(month)
		fx.attend(month)
		fx.go_on(month)
		posting = frappe.get_doc("Payroll Posting", draft.find(slips.entry_of(month), 0))
		posting.submit()
		self.assertEqual(self.balance(a.advances, party=self.employees[1]), 0)
		# an advance does not stand on the posting: it can be cancelled, and the advance is open again
		posting.cancel()
		self.assertEqual(-self.balance(a.advances, party=self.employees[1]), 3_000_000)

	# ---- remittances

	def test_remittances_clear_what_was_withheld(self):
		a = self.accounts
		self.posted()
		workshop = frappe.get_cached_value("Payroll Site", self.head, "workshop")
		sso = self.remittance("Social Security", workshop=workshop)
		self.assertEqual(sso.total, sum(line.amount for line in self.lines(rules=INSURANCE_RULES)))
		self.assertEqual(
			sso.total_employee, sum(line.amount for line in self.lines(rules=("insurance_employee",)))
		)
		self.assertEqual(self.balance(a.insurance), 0)
		self.remittance("Tax Office")
		self.assertEqual(self.balance(a.tax), 0)
		fund = self.remittance("Payee of Deductions", payee=self.fund)
		self.assertTrue(fund.total_employee and fund.total_employer)
		self.assertEqual(self.balance(a.deductions, party=self.fund), 0)
		# what was paid is not paid again
		with self.assertRaises(frappe.ValidationError):
			self.remittance("Tax Office")
		self.assertEqual(
			self.balance(a.bank),
			sso.total + fund.total + sum(line.amount for line in self.lines(rules=("tax",))),
		)
