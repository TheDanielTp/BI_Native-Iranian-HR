"""Which order and which contract apply on a day."""

from fractions import Fraction

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.localization.calendar import format_jalali

from iranian_erpnext_hr.personnel import (
	END,
	FULL_WEEK,
	HARD_JOB_WEEK,
	HIRE,
	HOURLY,
	LABOUR_SUPPLY,
	NO_TERMS,
	PART_TIME,
	RETURN,
	SUSPENSION,
	periods,
)

ORDER, CONTRACT = "Personnel Order", "Employment Contract"
NEVER = getdate("2999-12-31")


def orders_of(employee, until=None):
	"""Submitted orders in the order in which they apply. Of two with the same date the one submitted last applies."""
	filters = {"employee": employee, "docstatus": 1}
	if until:
		filters["effective_from"] = ("<=", until)
	return frappe.get_all(
		ORDER,
		filters,
		["name", "kind", "effective_from", "contract"],
		order_by="effective_from, submitted_on",
	)


def check_sequence(rows):
	"""A person is hired first, and hired again only after an end. A suspension is followed by a Return or an End."""
	employed = suspended = False
	for row in rows:
		day = format_jalali(row.effective_from)
		if row.kind == HIRE and employed:
			frappe.throw(
				_(
					"The person is employed already on {0}, so an order of the kind Hire is not possible."
				).format(day)
			)
		if row.kind != HIRE and not employed:
			frappe.throw(
				_("The person is not employed on {0}. The first order must be of the kind Hire.").format(day)
			)
		if suspended and row.kind not in (RETURN, END):
			frappe.throw(
				_("The person is suspended on {0}. The next order is a Return or an End.").format(day)
			)
		if row.kind == RETURN and not suspended:
			frappe.throw(
				_("The person is not suspended on {0}, so there is nothing to return from.").format(day)
			)
		employed, suspended = row.kind != END, row.kind == SUSPENSION


def first_order_date(employee):
	return orders_of(employee)[0].effective_from


def hired_on(employee, day):
	"""The first day of the present employment. The first order may be younger than the employment."""
	hires = [row.effective_from for row in orders_of(employee, day) if row.kind == HIRE]
	if len(hires) > 1:
		return hires[-1]
	return getdate(frappe.db.get_value("Employee", employee, "date_of_joining"))


def order_on(employee, day):
	"""The order in force. After the last day of work that is the order that ended it."""
	orders = orders_of(employee, day)
	return orders[-1] if orders else None


def contracts_of(employee):
	return [
		frappe._dict(row, until=min(getdate(row.ended_on or NEVER), getdate(row.to_date or NEVER)))
		for row in frappe.get_all(
			CONTRACT,
			{"employee": employee, "docstatus": 1},
			["name", "kind", "from_date", "to_date", "ended_on", "weekly_hours"],
			order_by="from_date",
		)
	]


def contract_on(employee, day):
	return next(
		(entry for entry in contracts_of(employee) if getdate(entry.from_date) <= day <= entry.until), None
	)


def contracted_share(contract, hard_job):
	"""The part of a full week a person works. Only a part-time contract, or an hourly one with fixed hours, has less."""
	if contract.kind not in (PART_TIME, HOURLY) or not contract.weekly_hours:
		return Fraction(1)
	full = HARD_JOB_WEEK if hard_job else FULL_WEEK
	return min(Fraction(1), Fraction(repr(float(contract.weekly_hours))) / full)


def in_force(company, day):
	"""Everybody whose order is in force on a day: employee -> order."""
	current = {}
	for row in frappe.get_all(
		ORDER,
		{"company": company, "docstatus": 1, "effective_from": ("<=", day)},
		["name", "employee", "kind"],
		order_by="effective_from, submitted_on",
	):
		current[row.employee] = row
	return {employee: row.name for employee, row in current.items() if row.kind not in NO_TERMS}


def orders_of_month(company, month):
	"""Every order that is in force on at least one day of the month: ``name``, ``employee`` and ``site``."""
	names = set(in_force(company, month.start).values())
	fields = ["name", "employee", "site"]
	return [
		*frappe.get_all(ORDER, {"name": ("in", list(names) or [""])}, fields),
		*frappe.get_all(
			ORDER,
			{
				"company": company,
				"docstatus": 1,
				"kind": ("not in", NO_TERMS),
				"effective_from": ("between", (month.start, month.end)),
				"name": ("not in", list(names) or [""]),
			},
			fields,
		),
	]


def people_of_month(company, month):
	"""Everybody whom the payroll of a month pays: an order in force on at least one day, and not paid by a supplier."""
	people = {row.employee for row in orders_of_month(company, month)}
	supplied = set(
		frappe.get_all(
			CONTRACT,
			{"company": company, "docstatus": 1, "kind": LABOUR_SUPPLY, "from_date": ("<=", month.end)},
			pluck="employee",
		)
	)
	return {
		employee
		for employee in people
		if employee not in supplied
		or any(
			entry.kind != LABOUR_SUPPLY
			and getdate(entry.from_date) <= month.end
			and entry.until >= month.start
			for entry in contracts_of(employee)
		)
	}


def hard_job_on(employee_doc, day):
	return bool(periods.row_on(employee_doc.get("ir_hard_job_periods") or [], day))


def sync_employee(employee, today=None):
	"""Copy the post of the order in force to the employee, where ERPNext and HRMS look for it."""
	order = order_on(employee, getdate(today))
	if order:
		sync_suspension(employee, order.kind)
	if not order or order.kind in NO_TERMS:
		return
	post = frappe.db.get_value(
		ORDER, order.name, ["site", "department", "designation", "grade", "staff_category"], as_dict=True
	)
	values = {
		"ir_site": post.site,
		"department": post.department,
		"designation": post.designation,
		"grade": post.grade,
		"ir_staff_category": post.staff_category,
	}
	contract = contract_on(employee, getdate(today))
	if contract:
		values["contract_end_date"] = contract.to_date
	current = frappe.db.get_value("Employee", employee, list(values), as_dict=True)
	if changed := {key: value for key, value in values.items() if (current[key] or None) != (value or None)}:
		frappe.db.set_value("Employee", employee, changed)


def sync_suspension(employee, kind):
	"""HRMS's status Suspended follows the suspension; an End leaves the status to HRMS's own exit."""
	status = frappe.db.get_value("Employee", employee, "status")
	if kind == SUSPENSION and status == "Active":
		frappe.db.set_value("Employee", employee, "status", "Suspended")
	elif kind not in NO_TERMS and status == "Suspended":
		frappe.db.set_value("Employee", employee, "status", "Active")


def sync_all():
	"""Every night: the orders and contracts that begin today."""
	today = getdate()
	people = set(frappe.get_all(ORDER, {"docstatus": 1, "effective_from": today}, pluck="employee"))
	people.update(frappe.get_all(CONTRACT, {"docstatus": 1, "from_date": today}, pluck="employee"))
	for employee in people:
		sync_employee(employee, today)
