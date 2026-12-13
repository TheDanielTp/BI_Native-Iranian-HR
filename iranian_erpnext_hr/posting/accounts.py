"""Which account a calculation line is posted to (design 4.5).

A line gets a purpose from its rule. The account comes from the account set of the line's site: the pay item in the site's
set, its purpose there, the pay item in the company's default set, its purpose there. Nothing found is a problem that
names the item and the site; nothing is guessed.
"""

from dataclasses import dataclass

import frappe
from frappe import _

from iranian_erpnext_hr.engine import model as m

EARNINGS, OVERTIME = "Wages and Salaries", "Overtime, Shifts and Holidays"
ALLOWANCES, BENEFITS = "Statutory Allowances", "Benefits"
EMPLOYER_INSURANCE, EMPLOYER_PLANS = "Employer Insurance", "Employer Share of Plans"
INSURANCE_PAYABLE, TAX_PAYABLE, DEDUCTIONS_PAYABLE = "Insurance Payable", "Tax Payable", "Deductions Payable"
LOANS, ADVANCES = "Employee Loans", "Advances"
PROVISION_EXPENSE, PROVISION_LIABILITY = "Provision Expense", "Provision Liability"
WAGES, ROUNDING = "wages", "rounding"  # the two accounts of the set itself
DEBIT, CREDIT = "expense_account", "liability_account"

PURPOSE_OF_RULE = {
	m.BASE: EARNINGS,
	m.SENIORITY: EARNINGS,
	m.DIFFERENCE: EARNINGS,
	**dict.fromkeys(m.ALLOWANCES, ALLOWANCES),
	**dict.fromkeys(m.PREMIUMS, OVERTIME),
	m.MISSION: BENEFITS,
	**dict.fromkeys(m.SETTLEMENT_RULES, BENEFITS),
	m.INSURANCE_EMPLOYEE: INSURANCE_PAYABLE,
	m.INSURANCE_EMPLOYER: EMPLOYER_INSURANCE,
	m.INSURANCE_UNEMPLOYMENT: EMPLOYER_INSURANCE,
	m.TAX: TAX_PAYABLE,
}
PLAN_DEDUCTION, PLAN_EMPLOYER = "deduction", "employer_share"
EMPLOYEE_PARTY = (ADVANCES, LOANS, ROUNDING)  # between the company and the person
PARTY_TYPES = ("", "Receivable", "Payable", "Equity")  # ERPNext takes a party only on these account types


@dataclass(frozen=True)
class Target:
	account: str
	party_type: str | None = None
	party: str | None = None


class Accounts:
	"""Answers for one company; reads each set, site, plan and policy once."""

	def __init__(self, company):
		self.company = company
		self.default = frappe.db.get_value("Payroll Company Settings", company, "default_account_set")
		self.per_employee = (
			frappe.db.get_value("Payroll Company Settings", company, "voucher_detail") != "One Total Row"
		)
		self.sets, self.sites, self.plans, self.fixed = {}, {}, {}, {}
		self.problems, self.failures = [], 0

	# ---- what a line is

	def purpose(self, line, policy=None):
		"""Purpose of a line, or ``None`` for a line that is not posted."""
		if line.rule == PLAN_DEDUCTION:
			plan = self.plan(line.reference)
			if plan.kind == "Advance":
				return ADVANCES
			return LOANS if plan.kind == "Loan" and not plan.payee else DEDUCTIONS_PAYABLE
		if line.rule == PLAN_EMPLOYER:
			return EMPLOYER_PLANS
		if line.rule in (m.ROUNDING_BROUGHT, m.ROUNDING_CARRIED):
			return ROUNDING
		if line.rule == m.GIVEN:
			return EARNINGS if self.in_fixed_wage(policy, line.salary_component) else BENEFITS
		return PURPOSE_OF_RULE.get(line.rule)

	def plan(self, name):
		if name not in self.plans:
			plan = (
				frappe.db.get_value(
					"Payroll Deduction Plan", name, ["employee", "deduction_type"], as_dict=True
				)
				or frappe._dict()
			)
			kind, payee = (
				frappe.db.get_value("Payroll Deduction Type", plan.deduction_type, ["kind", "payee"])
				if plan.deduction_type
				else (None, None)
			)
			self.plans[name] = frappe._dict(plan, kind=kind, payee=payee)
		return self.plans[name]

	def in_fixed_wage(self, policy, component):
		if (policy, component) not in self.fixed:
			self.fixed[policy, component] = bool(
				policy
				and frappe.db.get_value(
					"Payroll Policy Item", {"parent": policy, "salary_component": component}, "in_fixed_wage"
				)
			)
		return self.fixed[policy, component]

	# ---- where it goes

	def site(self, name):
		if name not in self.sites:
			self.sites[name] = (
				frappe.db.get_value(
					"Payroll Site", name, ["title", "cost_center", "project", "account_set"], as_dict=True
				)
				or frappe._dict()
			)
		return self.sites[name]

	def account_set(self, name):
		if name not in self.sets:
			self.sets[name] = frappe.get_cached_doc("Payroll Account Set", name) if name else None
		return self.sets[name]

	def chain(self, site):
		"""The account sets searched for a site, its own first."""
		names = [self.site(site).account_set, self.default]
		return [self.account_set(name) for name in dict.fromkeys(filter(None, names))]

	def find(self, site, side, purpose, component=None):
		"""Target of one side of a line, or ``None`` after noting the problem."""
		for account_set in self.chain(site):
			if purpose in (WAGES, ROUNDING):
				account = account_set.wages_payable if purpose == WAGES else account_set.rounding_account
				if account:
					return Target(account)
				continue
			for fieldname, value in (("salary_component", component), ("purpose", purpose)):
				for row in account_set.rows if value else ():
					if row.get(fieldname) == value and row.get(side):
						return Target(row.get(side), "Supplier" if row.party else None, row.party)
		if not self.chain(site):
			self.problem(
				_("{0} has no account set, and the company has no default account set.").format(site)
			)
		else:
			what = _("the wages payable account") if purpose == WAGES else _("the rounding account")
			if purpose not in (WAGES, ROUNDING):
				what = _("a debit account") if side == DEBIT else _("a credit account")
			self.problem(
				_("No account set of {0} has {1} for {2}.").format(
					self.site(site).title or site, what, component or _(purpose)
				)
			)

	def problem(self, message):
		self.failures += 1  # also a repeated one: the person's rows are incomplete
		if message not in self.problems:
			self.problems.append(message)

	def wages(self, site, employee):
		target = self.find(site, None, WAGES)
		return target and self.with_party(target, "Employee", employee if self.per_employee else None)

	def with_party(self, target, party_type, party):
		"""The target with this party, if the account takes one; an account that needs a party and gets none is a problem."""
		account_type = frappe.get_cached_value("Account", target.account, "account_type") or ""
		if party and account_type in PARTY_TYPES:
			return Target(target.account, party_type, party)
		if account_type in ("Receivable", "Payable") and not target.party:
			self.problem(
				_("{0} is a {1} account and needs a party: name it in the account set.").format(
					target.account, _(account_type)
				)
			)
		return target

	def credit_party(self, target, purpose, line, employee):
		if purpose in EMPLOYEE_PARTY:
			return self.with_party(target, "Employee", employee)
		if purpose in (DEDUCTIONS_PAYABLE, EMPLOYER_PLANS) and (payee := self.plan(line.reference).payee):
			return self.with_party(Target(target.account), "Supplier", payee)
		return self.with_party(target, None, None)

	# ---- one line

	def sides(self, line, site, employee, policy=None):
		"""[(Target, debit, credit)] of a calculation line; empty for a line that is not posted."""
		amount = int(line.amount or 0)
		if not amount or line.side not in ("Earning", "Deduction", "Employer"):
			return []
		purpose = self.purpose(line, policy)
		if purpose is None:
			self.problem(_("It is not known where {0} is posted.").format(line.salary_component))
			return []
		component = line.salary_component
		if line.side == "Earning":
			target = self.find(site, DEBIT, purpose, component)
			if target and purpose == ROUNDING:
				target = self.with_party(target, "Employee", employee)
			return [(target, amount, 0)] if target else []
		if line.side == "Deduction":
			target = self.find(site, CREDIT, purpose, component)
			return [(self.credit_party(target, purpose, line, employee), 0, amount)] if target else []
		expense = self.find(site, DEBIT, purpose, component)
		owed = INSURANCE_PAYABLE if purpose == EMPLOYER_INSURANCE else DEDUCTIONS_PAYABLE
		liability = self.find(site, CREDIT, owed, component)
		if not (expense and liability):
			return []
		return [(expense, amount, 0), (self.credit_party(liability, owed, line, employee), 0, amount)]
