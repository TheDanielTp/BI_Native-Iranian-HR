"""Which parameter set and which policy apply, and what they say, as the engine needs it."""

from fractions import Fraction

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.localization.calendar import format_jalali

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine import settlement as s
from iranian_erpnext_hr.snapshot import choices

PARAMETER_SET, POLICY = "Payroll Parameter Set", "Payroll Policy"
WAGE, INSURANCE, TAX = "Wage", "Social Security", "Salary Tax"
# what a salary-tax relief does (design 15.4, P1)
NO_TAX, REDUCED, EXEMPT_UP_TO = "No Tax", "Tax Reduced by a Percentage", "Exempt up to an Amount a Month"
RELIEF_EFFECTS = {NO_TAX: m.NO_TAX, REDUCED: m.REDUCED, EXEMPT_UP_TO: m.EXEMPT_UP_TO}


# ---- which one -------------------------------------------------------------------------------------------------------


def parameter_timeline(subject, start, end):
	"""``[(from_date, name), ...]`` for ``engine.segments.cut``.

	For a day the version with the latest effective date on or before it applies; between two of the same date, the one
	issued last."""
	rows = frappe.get_all(
		PARAMETER_SET,
		{"subject": subject, "docstatus": 1, "effective_from": ("<=", end)},
		["name", "effective_from"],
		order_by="effective_from, issued_on, submitted_on",
	)
	if not rows or rows[0].effective_from > getdate(start):
		frappe.throw(
			_("There is no submitted Payroll Parameter Set for {0} on {1}.").format(
				_(subject), format_jalali(start)
			)
		)
	latest = {row.effective_from: row.name for row in rows}
	first = max(date for date in latest if date <= getdate(start))
	return [(date, name) for date, name in latest.items() if date >= first]


def parameter_set_on(subject, date):
	return parameter_timeline(subject, date, date)[-1][1]


def policy_of(company, month):
	"""The policy for a whole ``PayrollMonth``: it begins with a month, so a month never has two."""
	name = find_policy(company, month)
	if not name:
		frappe.throw(
			_("{0} has no submitted Payroll Policy for {1}.").format(company, format_jalali(month.start))
		)
	return name


def find_policy(company, month):
	"""The policy for the month, or None."""
	names = frappe.get_all(
		POLICY,
		{"company": company, "docstatus": 1, "effective_from": ("<=", month.start)},
		order_by="effective_from desc, submitted_on desc",
		limit=1,
		pluck="name",
	)
	return names[0] if names else None


# ---- what it says ----------------------------------------------------------------------------------------------------


def percent(value):
	"""7 % as an exact 7/100. The database has decimals and Python floats, so the shortest way to write it counts."""
	return Fraction(repr(float(value or 0))) / 100


def rial(value):
	return int(value or 0)


def wage_parameters(name):
	doc = frappe.get_cached_doc(PARAMETER_SET, name)
	return m.WageParameters(
		minimum_daily_wage=rial(doc.minimum_daily_wage),
		housing=rial(doc.housing),
		goods=rial(doc.goods),
		marriage=rial(doc.marriage),
		child_days=Fraction(doc.child_days),
	)


def insurance_parameters(name):
	doc = frappe.get_cached_doc(PARAMETER_SET, name)
	return m.InsuranceParameters(
		employee_rate=percent(doc.employee_rate),
		employer_rate=percent(doc.employer_rate),
		unemployment_rate=percent(doc.unemployment_rate),
		daily_minimum=rial(doc.daily_minimum),
		daily_maximum=rial(doc.daily_maximum),
	)


def tax_parameters(name):
	doc = frappe.get_cached_doc(PARAMETER_SET, name)
	return m.TaxParameters(
		brackets=tuple(m.Bracket(rial(row.above), percent(row.rate)) for row in doc.brackets),
		eid_part=Fraction(doc.eid_twelfths, 12),
		non_cash_part=Fraction(doc.non_cash_twelfths, 12),
		other_employer_rate=percent(doc.other_employer_rate),
	)


def tax_reliefs(name, kinds):
	"""The engine's reliefs of ``kinds`` under the salary tax parameters ``name``."""
	doc = frappe.get_cached_doc(PARAMETER_SET, name)
	rows = {row.relief_kind: row for row in doc.get("reliefs") or []}
	missing = sorted(set(kinds) - set(rows))
	if missing:
		frappe.throw(
			_("The salary tax parameters {0} do not say what {1} does.").format(name, ", ".join(missing)),
			title=_("Payroll Calculation"),
		)
	return tuple(
		m.TaxRelief(
			kind=kind,
			effect=RELIEF_EFFECTS[rows[kind].effect],
			rate=percent(rows[kind].rate),
			amount=rial(rows[kind].amount),
			combinable=bool(rows[kind].combinable),
		)
		for kind in sorted(kinds)
	)


def policy(doc):
	"""The engine's Policy of a Payroll Policy document that has an answer to every question."""
	exempt = doc.allowances_in_tax and choices.SWITCHES["allowances_in_tax"][doc.allowances_in_tax]
	return m.Policy(
		items=tuple(pay_item(row) for row in doc.items),
		allowances_exempt_from=jalali_date(doc.allowances_exempt_from)
		if exempt == m.ALLOWANCES_EXEMPT
		else None,
		holiday_premium=percent(doc.holiday_premium) if doc.holiday_work == choices.WITH_PREMIUM else None,
		part_time_allowances={
			rule: choices.PART_TIME[doc.get(field)]
			for field, rule in choices.PART_TIME_ALLOWANCES.items()
			if choices.PART_TIME[doc.get(field)]
		},
		**{field: options[doc.get(field)] for field, options in choices.SWITCHES.items()},
	)


def terms(doc):
	"""The settlement answers of a policy, for ``engine.settlement``. An unanswered one is None, as "not used" is."""

	def answer(field):
		return choices.SETTLEMENT[field].get(doc.get(field)) if doc.get(field) else None

	def days(field, switch):
		return Fraction(repr(float(doc.get(field) or 0))) if answer(switch) else None

	return s.Terms(
		severance_base=answer("severance_base"),
		yearly_severance=answer("yearly_severance"),
		service_by=answer("service_by"),
		resignation_days=days("resignation_days", "resignation_severance"),
		death_days=days("death_days", "death_severance"),
		eid_base=answer("eid_base"),
		leave_pay_base=answer("leave_pay_base"),
		leave_above_limit=answer("leave_above_limit"),
	)


def pay_item(row):
	rule = choices.RULES[row.rule]
	return m.PayItem(
		item=row.salary_component,
		rule=rule,
		in_fixed_wage=bool(row.in_fixed_wage),
		in_total_wage=bool(row.in_total_wage),
		insurable=choices.INSURANCE.get(row.insurance, False),
		tax=choices.TAX.get(row.tax, m.TAXABLE),
		part_month=choices.PART_MONTH[row.part_month or "As in the Policy"],
	)


def jalali_date(value):
	return format_jalali(value).replace("/", "-") if value else None


# ---- whether it was used ---------------------------------------------------------------------------------------------


def slips_since(doc):
	"""Filters for the submitted slips of months that end on or after the version's effective date."""
	filters = {"docstatus": 1, "end_date": (">=", doc.effective_from)}
	if doc.get("employee"):
		return {**filters, "employee": doc.employee}
	companies = frappe.get_all("Payroll Company Settings", {"enabled": 1}, pluck="company")
	filters["company"] = doc.company if doc.doctype == POLICY else ("in", companies or [""])
	return filters


def refuse_if_used(doc):
	"""A version or an order that a submitted slip may have been calculated with stays as it is. What is wrong in it is corrected
	by a newer one and a recalculation."""
	slip = frappe.get_all(
		"Salary Slip", {**slips_since(doc), "modified": (">=", doc.submitted_on)}, limit=1, pluck="name"
	)
	if slip:
		frappe.throw(
			_(
				"{0} was used by submitted salary slips, for example {1}, so it cannot be cancelled. Submit a newer one instead."
			).format(doc.name, frappe.utils.get_link_to_form("Salary Slip", slip[0])),
			title=_("Document Is in Use"),
		)
