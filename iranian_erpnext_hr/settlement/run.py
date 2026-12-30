"""Working out a settlement: the calculated amounts, then tax and deductions by the engine, kept as a calculation record."""

from fractions import Fraction

import frappe
from frappe import _
from frappe.utils import cint, getdate

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine import settlement as s
from iranian_erpnext_hr.engine.calculate import settle
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.engine.result import DEDUCTION, EARNING
from iranian_erpnext_hr.filing import MAIN, TAX_LIST
from iranian_erpnext_hr.inputs import plans
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.calculation import Calculation
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import periods
from iranian_erpnext_hr.records import ACTIVE, DRAFT, RECORD, SUPERSEDED, history, store
from iranian_erpnext_hr.settlement import CLAIM, TERMINATION
from iranian_erpnext_hr.settlement import case as c
from iranian_erpnext_hr.snapshot import choices, messages, versions
from iranian_erpnext_hr.snapshot.person import TAX_STATUS

CLEARED = ("Loan", "Advance")  # what a termination takes in full


def check_month(doc):
	"""The month of the date takes the settlement into its tax: it must not be filed yet."""
	month = locks.month_on(doc.company, getdate(doc.settlement_date))
	if not month:
		frappe.throw(_("There is no Payroll Month for {0} yet.").format(doc.settlement_date))
	if month.status in locks.FINAL:
		frappe.throw(
			_("{0} is {1}. Date the settlement in a month that is not filed.").format(
				month.name, _(month.status)
			)
		)
	if name := frappe.db.get_value(TAX_LIST, {"payroll_month": month.name, "docstatus": 1, "kind": MAIN}):
		frappe.throw(
			_("The tax list {0} of {1} is submitted. Date the settlement in a later month.").format(
				name, month.name
			)
		)
	return month


def calculate(doc):
	"""Fills the form and keeps a draft record. Returns the problems."""
	month = check_month(doc)
	doc.payroll_month = month.name
	try:
		if doc.purpose != CLAIM:
			fill_amounts(doc)
		elif any(not cint(row.belongs_to_year) for row in doc.lines):
			raise CalculationError("Each amount of a claim says the year it belongs to.")
		result, calculation = work_out(doc, month)
	except CalculationError as error:
		return [messages.text(error.message, *error.values)]
	doc.record = store.keep(calculation, {"settlement": doc.name})
	doc.total_earnings = result.total(EARNING)
	doc.total_tax = result.tax
	doc.total_deductions = result.total(DEDUCTION)
	doc.net_pay = result.net
	notes = [messages.text(*note) for note in result.notes]
	if doc.flags.eid_below:
		notes.append(
			_("The Eid is lower than the days of the wage parameter set give for the months worked.")
		)
	doc.notes = "\n".join(notes)
	return []


def fill_amounts(doc):
	if doc.leave_days in (None, "") or (not doc.leave_days and doc.is_new()):
		balance = c.leave_balance(doc.employee, doc.company, doc.settlement_date)
		if balance is not None:
			doc.leave_days = balance
	reason = choices.REASONS.get(doc.reason) if doc.purpose == TERMINATION else None
	found, facts = c.case(
		doc.employee,
		doc.company,
		doc.settlement_date,
		doc.purpose,
		reason,
		doc.leave_days,
		doc.unpaid_days_before,
		doc.name,
		(doc.eid_change, doc.eid_change_days) if doc.eid_change else None,
	)
	doc.flags.eid_below = s.eid_days(found) < Fraction(found.eid_days) * found.eid_months / 12
	doc.site = doc.site or facts.pop("site")
	facts.pop("site", None)
	doc.update(facts)
	items = item_of_rule(doc)
	given = [row for row in doc.lines if not row.calculated]
	doc.set("lines", [])
	for entry in s.amounts(found):
		if entry.rule not in items:
			raise CalculationError("The policy has no pay item for the rule {0}.", entry.rule)
		doc.append(
			"lines",
			{
				"salary_component": items[entry.rule],
				"rule": entry.rule,
				"amount": entry.amount,
				"calculated": 1,
				"working": working(entry),
			},
		)
	for row in given:
		doc.append("lines", row.as_dict(no_default_fields=True))


LABELS = {
	"days": "Days",
	"base": "Daily Base",
	"years": "Years of Service",
	"paid_on_account": "Paid on Account",
	"year": "Eid of a Full Year",
	"months": "Months",
	"paid": "Already Paid",
}


def working(entry):
	"""The inputs of an amount in words a person reads: whole rials with separators, fractions to four places."""
	parts = []
	for key, value in entry.inputs.items():
		number = float(value)
		text = f"{int(number):,}" if number == int(number) else f"{number:,.4f}".rstrip("0")
		parts.append(f"{_(LABELS.get(key, key))}: {text}")
	return "، ".join(parts) if frappe.local.lang == "fa" else ", ".join(parts)


def item_of_rule(doc):
	policy = c.policy_doc(doc.company, c.last_day_of_work(doc.employee, doc.settlement_date))
	return {choices.RULES[row.rule]: row.salary_component for row in policy.items}


def work_out(doc, month):
	last = c.last_day_of_work(doc.employee, doc.settlement_date)
	jalali = PayrollMonth.of(getdate(doc.settlement_date))
	policy_name = versions.policy_of(doc.company, PayrollMonth.of(last))
	policy_doc = frappe.get_cached_doc(versions.POLICY, policy_name)
	policy = versions.policy(policy_doc)
	# design 15.9, R9: the whole open balance, or nothing; what is not deducted stays receivable in the ledger
	takes_debts = (
		doc.purpose == TERMINATION and choices.PROCESS["termination_debts"][policy_doc.termination_debts]
	)
	if doc.purpose == CLAIM and policy.difference_taxed_in == m.MONTH_IT_BELONGS_TO:
		raise CalculationError(
			"The policy taxes differences in the month they belong to. A claim cannot be taxed that way yet."
		)
	if not doc.lines:
		raise CalculationError("The settlement has no amount.")
	site = doc.site or c.bases(doc.employee, last)[2]
	workshop = frappe.get_cached_value("Payroll Site", site, "workshop") if site else ""
	employee = frappe.get_doc("Employee", doc.employee)
	status = periods.row_on(employee.get("ir_tax_periods") or [], last)
	if not status:
		raise CalculationError("{0} has no tax status on {1}.", employee.employee_name, str(last))
	tax_set = versions.parameter_set_on(versions.TAX, jalali.start)
	snapshot = m.Snapshot(
		year=jalali.year,
		month=jalali.month,
		days=jalali.days,
		policy=policy,
		wage_parameters={},
		insurance_parameters={},
		tax_parameters=versions.tax_parameters(tax_set),
		segments=(),
		workshops={},
		tax_status=TAX_STATUS[status.status],
		given=tuple(
			m.Given(row.salary_component, int(row.amount), site, workshop or "", source=doc.name)
			for row in doc.lines
		),
		deductions=tuple(cleared(doc, jalali)) if takes_debts else (),
		same_month=history.same_month(doc.employee, month.name, leave_out=doc.name),
		year_before=history.year_before(doc.employee, jalali),
	)
	result = settle(snapshot)
	calculation = Calculation(
		employee=doc.employee,
		payroll_month=month.name,
		home=site,
		policy=policy_name,
		parameter_sets=(tax_set,),
		notes=(),
		snapshot=snapshot,
		result=result,
	)
	return result, calculation


def cleared(doc, month):
	"""The open balances of loans and advances, taken in full when work ends; what does not fit stays receivable."""
	for name in frappe.get_all(plans.PLAN, {"employee": doc.employee, "docstatus": 1}, pluck="name"):
		plan = frappe.get_cached_doc(plans.PLAN, name)
		kind = frappe.get_cached_doc(plans.TYPE, plan.deduction_type)
		if kind.kind not in CLEARED:
			continue
		if plans.waits(plan):  # the money was never given
			continue
		balance = plans.balance_of(plan, month.after(1))
		if balance:
			yield m.Deduction(
				reference=plan.name,
				item=kind.deduction_item,
				kind=plans.KINDS[kind.kind],
				amount=balance,
				balance=balance,
			)


def activate(doc):
	frappe.db.set_value(RECORD, {"settlement": doc.name, "status": DRAFT}, "status", ACTIVE)
	plans.refresh_status(doc.employee)


def supersede(doc):
	frappe.db.set_value(RECORD, {"settlement": doc.name, "status": ACTIVE}, "status", SUPERSEDED)
	for name in frappe.get_all(RECORD, {"settlement": doc.name, "status": DRAFT}, pluck="name"):
		frappe.delete_doc(RECORD, name, ignore_permissions=True, force=True)
	plans.refresh_status(doc.employee)
