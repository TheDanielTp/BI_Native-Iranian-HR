"""The vouchers of a month's payroll, built from its approved calculation records (design 9.1)."""

import frappe
from frappe import _

from iranian_erpnext_hr.posting import accounts as a
from iranian_erpnext_hr.posting import vouchers as v
from iranian_erpnext_hr.records import ACTIVE, LINE, RECORD


def records(payroll_month):
	"""The month's approved records that a submitted slip pays, with their lines, ordered by site and person."""
	found = frappe.get_all(
		RECORD,
		filters={"payroll_month": payroll_month, "status": ACTIVE, "salary_slip": ("is", "set")},
		fields=["name", "employee", "employee_name", "site", "policy", "net_pay", "salary_slip"],
		order_by="site asc, employee asc",
	)
	lines = frappe.get_all(
		LINE,
		filters={"parent": ("in", [record.name for record in found] or [""]), "parenttype": RECORD},
		fields=["parent", "side", "salary_component", "amount", "rule", "site", "workshop", "reference"],
		order_by="idx asc",
	)
	by_record = {}
	for line in lines:
		by_record.setdefault(line.parent, []).append(line)
	for record in found:
		record.lines = by_record.get(record.name, [])
	return found


def build(company, payroll_month):
	"""([voucher rows], problems) of a month."""
	resolver = a.Accounts(company)
	tafsili = v.Tafsili(company)
	people = []
	for record in records(payroll_month):
		rows = person_rows(resolver, tafsili, record)
		if rows is not None:
			people.append(rows)
	problems = list(resolver.problems)
	if problems:
		return [], problems
	return [list(rows.lines()) for rows in v.group(people)], problems


def person_rows(resolver, tafsili, record):
	rows = v.Rows()
	label = record.employee_name or record.employee
	failures = resolver.failures
	for line in record.lines:
		site = line.site or record.site
		for target, debit, credit in resolver.sides(line, site, record.employee, record.policy):
			add(
				rows,
				resolver,
				tafsili,
				target,
				debit,
				credit,
				site,
				record.employee,
				line.salary_component,
				debit,
			)
	target = resolver.wages(record.site, record.employee)
	if target and record.net_pay:
		add(
			rows,
			resolver,
			tafsili,
			target,
			0,
			int(record.net_pay),
			record.site,
			record.employee,
			_("Net Pay"),
			False,
		)
	if resolver.failures > failures:
		return None  # the problem is named already; the rows cannot balance without it
	debit, credit = rows.totals()
	if debit != credit:
		resolver.problem(
			_("The lines of {0} do not balance: {1} debit and {2} credit.").format(label, debit, credit)
		)
		return None
	return rows


def add(rows, resolver, tafsili, target, debit, credit, site, employee, what, is_cost):
	"""A cost row carries the site's cost center and project; a balance row carries neither."""
	place = resolver.site(site)
	cost_center, project = (place.cost_center, place.project) if is_cost else (None, None)
	layers, problem = tafsili.values(target, employee, cost_center, project)
	if problem:
		resolver.problem(
			_("{0}, {1}: {2}").format(
				frappe.db.get_value("Employee", employee, "employee_name"), target.account, problem
			)
		)
	rows.add(target, debit, credit, cost_center, project, layers, what)
