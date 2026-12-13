"""The Jalali year of yearly leave (design 12).

HRMS keeps the balance: a Leave Allocation per person and Jalali year, Leave Applications, and one Leave Adjustment per
allocation for hourly leave. What is added here:

* the days a person is entitled to in a year: the days of the parameter set, by the days employed under the Labour Code in
  that year, more on the days of a hard and harmful job;
* what is carried from the year before, at most ``law.LEAVE_CARRIED`` days (Art. 66);
* the balance earned so far: an allocation is for the whole year, but on a day of the year only the share of the days up
  to that day is earned. A settlement and a provision use this balance;
* the hourly leave of the approved months, as the days of one Leave Adjustment of the year's allocation.
"""

from fractions import Fraction

import frappe
from frappe import _
from frappe.utils import add_days, flt, get_link_to_form, getdate

from iranian_erpnext_hr.engine import law
from iranian_erpnext_hr.inputs.times import minutes
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import FEES, LABOUR_SUPPLY, terms
from iranian_erpnext_hr.problems import attempt
from iranian_erpnext_hr.snapshot import choices, versions

ALLOCATION = "Yearly Leave Allocation"
ALLOCATION_ROW = "Yearly Leave Allocation Row"
PAID, UNPAID, BY_SSO = "paid_leave", "unpaid_leave", "sso_paid_days"
PRECISION = 2  # days


def yearly_type(company):
	return frappe.get_cached_value("Payroll Company Settings", company, "yearly_leave_type")


def column(leave_type):
	"""Where the days of a leave type go in the work summary."""
	unpaid, by_sso = frappe.get_cached_value("Leave Type", leave_type, ["is_lwp", "ir_paid_by_sso"])
	return BY_SSO if by_sso else UNPAID if unpaid else PAID


def year_of(year):
	return PayrollMonth(year, 1).start, PayrollMonth(year, 12).end


# ---- entitlement


def employed(employee, first, last):
	"""The days between ``first`` and ``last`` under a contract of the Labour Code, as ``[(first, last)]``."""
	found = []
	for contract in terms.contracts_of(employee):
		if contract.kind in (*FEES, LABOUR_SUPPLY):
			continue
		start, end = max(getdate(contract.from_date), first), min(contract.until, last)
		if start <= end:
			found.append((start, end))
	return found


def days_per_year(day):
	"""``(yearly leave, yearly leave in a hard and harmful job)`` of the wage parameter set of the day."""
	doc = frappe.get_cached_doc(versions.PARAMETER_SET, versions.parameter_set_on(versions.WAGE, day))
	return Fraction(repr(flt(doc.yearly_leave_days))), Fraction(repr(flt(doc.hard_job_leave_days))), doc.name


def entitlement(employee, year):
	"""``(first day, days)`` of the yearly leave of a person in a Jalali year, or ``(None, 0)`` if not employed then."""
	first, last = year_of(year)
	periods = employed(employee, first, last)
	if not periods:
		return None, 0
	person = frappe.get_cached_doc("Employee", employee)
	total = Fraction(0)
	for start, end in periods:
		day = start
		normal, hard, parameters = days_per_year(day)
		while day <= end:
			if terms.hard_job_on(person, day):
				if not hard:
					frappe.throw(
						_(
							"The wage parameter set {0} does not give the yearly leave in a hard and harmful job."
						).format(parameters)
					)
				total += hard
			else:
				if not normal:
					frappe.throw(
						_("The wage parameter set {0} does not give the days of yearly leave.").format(
							parameters
						)
					)
				total += normal
			day = add_days(day, 1)
	return min(start for start, _end in periods), round(float(total / ((last - first).days + 1)), PRECISION)


def carried(employee, leave_type, year):
	"""``(carried, above the limit)``: the balance at the end of the year before. What is above the limit lapses or is paid
	by the yearly settlement, as the policy says. A balance below zero is carried as it is."""
	before = add_days(year_of(year)[0], -1)
	if not allocation_on(employee, leave_type, before):
		return 0, 0
	balance = hrms_balance(employee, leave_type, before)
	return min(balance, law.LEAVE_CARRIED), max(balance - law.LEAVE_CARRIED, 0)


def allocation_on(employee, leave_type, day):
	return frappe.db.get_value(
		"Leave Allocation",
		{
			"employee": employee,
			"leave_type": leave_type,
			"docstatus": 1,
			"from_date": ("<=", day),
			"to_date": (">=", day),
		},
	)


def hrms_balance(employee, leave_type, day):
	from hrms.hr.doctype.leave_application.leave_application import get_leave_balance_on

	return flt(get_leave_balance_on(employee, leave_type, getdate(day)), PRECISION)


def balance(employee, company, day):
	"""The yearly leave balance earned up to a day, or None when the settings name no yearly leave type."""
	leave_type = yearly_type(company)
	if not leave_type:
		return None
	day = getdate(day)
	total = hrms_balance(employee, leave_type, day)
	row = frappe.db.get_value(
		ALLOCATION_ROW,
		{"employee": employee, "docstatus": 1, "from_date": ("<=", day), "to_date": (">=", day)},
		["from_date", "to_date", "entitled"],
		as_dict=True,
	)
	if row:
		later = (getdate(row.to_date) - day).days
		total -= flt(row.entitled) * later / ((getdate(row.to_date) - getdate(row.from_date)).days + 1)
	return flt(total, PRECISION)


# ---- hourly leave


def hours_in_day(company, month):
	policy = frappe.get_cached_doc(versions.POLICY, versions.policy_of(company, month))
	return choices.SWITCHES["hours_in_day"].get(policy.hours_in_day)


def hourly_minutes(payroll_month):
	"""employee -> minutes of hourly leave in the submitted work summaries of a month."""
	found = {}
	summaries = frappe.get_all(
		"Monthly Work Summary",
		{"payroll_month": payroll_month, "docstatus": 1, "correction": 0},
		pluck="name",
	)
	for row in frappe.get_all(
		"Monthly Work Row",
		{"parent": ("in", summaries or [""]), "hourly_leave": ("is", "set")},
		["employee", "hourly_leave"],
	):
		found[row.employee] = found.get(row.employee, 0) + minutes(row.hourly_leave)
	return {employee: value for employee, value in found.items() if value}


def to_balance(month, problem):
	"""When a month is approved: the hourly leave of its people goes to their balance. ``problem(message, employee)``."""
	if not yearly_type(month.company):
		return  # the balance is kept outside the system, as before
	for employee in sorted(hourly_minutes(month.name)):
		_result, message = attempt(lambda employee=employee: adjust(employee, month, including=month.name))
		if message:
			problem(message, employee)


def from_balance(month):
	"""When an approved month is sent back: its hourly leave leaves the balance again."""
	if yearly_type(month.company):
		for employee in sorted(hourly_minutes(month.name)):
			adjust(employee, month, excluding=month.name)


def adjust(employee, month, including=None, excluding=None):
	"""Make the hourly leave adjustment of the year's allocation equal the hourly leave of the approved months of the
	year. HRMS allows one adjustment per allocation, so it is cancelled and made again."""
	leave_type, jalali = yearly_type(month.company), month.jalali
	allocation = allocation_on(employee, leave_type, jalali.end)
	if not allocation:
		frappe.throw(_("There is no {0} allocation for {1}.").format(_(leave_type), month.name))
	first, last = year_of(jalali.year)
	months = frappe.get_all(
		locks.MONTH,
		{"company": month.company, "start_date": ("between", (first, last)), "status": ("in", locks.PAID)},
		pluck="name",
	)
	months = {*months, *([including] if including else [])} - {excluding}
	total = sum(hourly_minutes(name).get(employee, 0) for name in months)
	day_length = hours_in_day(month.company, jalali)
	if total and not day_length:
		frappe.throw(
			_("Hourly leave becomes days by the hours in a day, which the policy says are not used.")
		)
	days = flt(Fraction(total, 60) / day_length, PRECISION) if total else 0
	existing = frappe.db.get_value(
		"Leave Adjustment",
		{"leave_allocation": allocation, "docstatus": 1},
		["name", "leaves_to_adjust", "ir_hourly_leave"],
		as_dict=True,
	)
	if existing and not existing.ir_hourly_leave:
		frappe.throw(
			_(
				"{0} was made by hand. Hourly leave needs the only adjustment of the allocation: cancel it and change the allocation instead."
			).format(get_link_to_form("Leave Adjustment", existing.name))
		)
	if existing and flt(existing.leaves_to_adjust, PRECISION) == days:
		return
	if existing:
		doc = frappe.get_doc("Leave Adjustment", existing.name)
		doc.flags.ignore_permissions = True
		doc.cancel()
	if not days:
		return
	held = frappe.get_doc("Leave Allocation", allocation)
	frappe.get_doc(
		{
			"doctype": "Leave Adjustment",
			"employee": employee,
			"leave_type": leave_type,
			"leave_allocation": allocation,
			"from_date": held.from_date,
			"to_date": held.to_date,
			"allocated_leaves": held.total_leaves_allocated,
			"posting_date": jalali.end,
			"adjustment_type": "Reduce",
			"leaves_to_adjust": days,
			"ir_hourly_leave": 1,
			"reason_for_adjustment": _("Hourly leave of the approved months up to {0}").format(month.name),
		}
	).insert(ignore_permissions=True).submit()
