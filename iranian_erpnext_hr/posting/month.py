"""The vouchers of a month's payroll, built from its approved calculation records (design 9.1)."""

from fractions import Fraction

import frappe
from frappe import _
from frappe.utils import getdate

from iranian_erpnext_hr.engine import rounding
from iranian_erpnext_hr.personnel import periods
from iranian_erpnext_hr.posting import accounts as a
from iranian_erpnext_hr.posting import vouchers as v
from iranian_erpnext_hr.records import ACTIVE, LINE, RECORD


def records(payroll_month=None, settlement=None, posted_settlements=False):
	"""Approved records with their lines, ordered by site and person: those a submitted slip of the month pays, or one
	settlement's. With ``posted_settlements`` the month's settlements whose posting is submitted are added."""
	filters = {"status": ACTIVE}
	if settlement:
		filters["settlement"] = settlement
	else:
		filters.update({"payroll_month": payroll_month, "salary_slip": ("is", "set")})
	found = frappe.get_all(RECORD, filters=filters, fields=FIELDS, order_by="site asc, employee asc")
	if posted_settlements:
		posted = frappe.get_all(
			"Payroll Posting",
			{"payroll_month": payroll_month, "docstatus": 1, "employee_settlement": ("is", "set")},
			pluck="employee_settlement",
		)
		if posted:
			found += frappe.get_all(
				RECORD,
				filters={"status": ACTIVE, "settlement": ("in", posted)},
				fields=FIELDS,
				order_by="employee asc",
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


FIELDS = [
	"name",
	"employee",
	"employee_name",
	"site",
	"policy",
	"net_pay",
	"salary_slip",
	"settlement",
	"payroll_month",
]


class Splits:
	"""The cost split of each person (design 15.4, P4): [(cost center, project, share)] of a month, or none."""

	def __init__(self):
		self.rows = {}

	def of(self, employee, payroll_month=None, day=None):
		if not (payroll_month or day):
			return []
		if employee not in self.rows:
			self.rows[employee] = frappe.get_all(
				"Employee Cost Split",
				{"parent": employee, "parenttype": "Employee", "parentfield": "ir_cost_splits"},
				["from_date", "to_date", "cost_center", "project", "share"],
				order_by="idx asc",
			)
		day = getdate(day or frappe.get_cached_value("Payroll Month", payroll_month, "start_date"))
		return [row for row in self.rows[employee] if periods.covers(row, day)]


def build(company, payroll_month=None, found=None, usage=None):
	"""([voucher rows], problems) of a month, or of the records given. ``usage`` is {rule: amount} taken from provisions."""
	resolver = a.Accounts(company)
	tafsili = v.Tafsili(company)
	splits = Splits()
	people = []
	for record in records(payroll_month) if found is None else found:
		rows = person_rows(resolver, tafsili, record, usage or {}, splits)
		if rows is not None:
			people.append(rows)
	problems = list(resolver.problems)
	if problems:
		return [], problems
	return [list(rows.lines()) for rows in v.group(people)], problems


def person_rows(resolver, tafsili, record, usage=None, splits=None):
	rows = v.Rows()
	split = (splits or Splits()).of(record.employee, record.get("payroll_month"))
	label = record.employee_name or record.employee
	failures = resolver.failures
	usage = dict(usage or {})
	for line in record.lines:
		site = line.site or record.site
		for target, debit, credit, *cost in from_provision(resolver, line, site, record, usage):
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
				cost[0] if cost else debit,
				split,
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


def add(rows, resolver, tafsili, target, debit, credit, site, employee, what, is_cost, split=()):
	"""A cost row carries the site's cost center and project, or is shared by the person's cost split; a balance row
	carries neither."""
	place = resolver.site(site)
	if not is_cost:
		parts = [(debit, credit, None, None)]
	elif not split:
		parts = [(debit, credit, place.cost_center, place.project)]
	else:
		weights = [Fraction(str(row.share)) for row in split]
		parts = [
			(part_debit, part_credit, row.cost_center, row.project or place.project)
			for row, part_debit, part_credit in zip(
				split, rounding.split(debit, weights), rounding.split(credit, weights), strict=True
			)
		]
	for part_debit, part_credit, cost_center, project in parts:
		layers, problem = tafsili.values(target, employee, cost_center, project)
		if problem:
			resolver.problem(
				_("{0}, {1}: {2}").format(
					frappe.db.get_value("Employee", employee, "employee_name"), target.account, problem
				)
			)
		rows.add(target, part_debit, part_credit, cost_center, project, layers, what)


def from_provision(resolver, line, site, record, usage):
	"""The sides of a line; what a provision already holds is debited to the provision, not to the expense."""
	sides = resolver.sides(line, site, record.employee, record.policy)
	used = min(usage.get(line.rule, 0), int(line.amount or 0)) if line.side == "Earning" else 0
	if not used or not sides:
		return sides
	usage[line.rule] -= used
	provision = resolver.find(site, a.CREDIT, a.PROVISION_LIABILITY, line.salary_component)
	if not provision:
		return []
	(target, debit, credit), *rest = sides
	# the provision is a balance, not a cost: it gets no cost center
	return [(target, debit - used, credit), (provision, used, 0, False), *rest]
