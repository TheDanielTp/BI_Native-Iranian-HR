"""Group headcount and cost (design 13.2): people by education, contract kind, staff category and site, their
average number over the period, base, overtime and other cost per person and month, beside the approved headcount, and
the training of the period in minutes per person.

Only aggregates are shown, so the group's viewer reads it without seeing anybody's pay. Supplied workers are paid by their supplier: their cost is the movement of the company's labour supply
accounts, shared evenly over their person-months.
"""

import frappe
from frappe import _
from frappe.utils import getdate

from iranian_erpnext_hr import access
from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import terms, training
from iranian_erpnext_hr.records import ACTIVE, LINE, RECORD, reading

HEADCOUNT = "Headcount Approval"
COST_SIDES = ("Earning", "Employer")
OVERTIME = set(m.PREMIUMS)
GROUPS = {
	"Full Time": _("Full Time"),
	"Labour Supply": _("Labour Supply"),
}  # everything else is part time and the like


def execute(filters=None):
	filters = frappe._dict(filters or {})
	for field, label in (("company", _("Company")), ("from_date", _("From Date")), ("to_date", _("To Date"))):
		if not filters.get(field):
			frappe.throw(_("Choose {0}.").format(label))
	check_access(filters.company)
	months = frappe.get_all(
		"Payroll Month",
		{
			"company": filters.company,
			"start_date": ("<=", filters.to_date),
			"end_date": (">=", filters.from_date),
		},
		["name", "start_date", "end_date"],
		order_by="start_date asc",
	)
	groups = {}
	where = {}  # (employee, month) -> key
	for month in months:
		for contract in contracts_of_month(filters.company, month):
			key = key_of(contract, filters.by_education)
			group = groups.setdefault(
				key, frappe._dict(person_months=0, base=0, overtime=0, other=0, minutes=0)
			)
			group.person_months += 1
			where[(contract.employee, month.name)] = key
	add_pay(groups, where, [month.name for month in months])
	unknown = add_training(groups, where, months)
	supplied = labour_supply_cost(filters)
	supplied_months = sum(group.person_months for key, group in groups.items() if key[1] == "Labour Supply")
	approved = approvals(filters) if not filters.by_education else {}
	rows = []
	for key in sorted(groups, key=lambda key: tuple(value or "" for value in key)):
		group = groups[key]
		site, kind, category, education = key
		if kind == "Labour Supply" and supplied_months:
			group.other += supplied * group.person_months / supplied_months
		count = group.person_months or 1
		average = group.person_months / max(len(months), 1)
		rows.append(
			{
				"site": site,
				"contract_kind": _(kind) if kind else None,
				"cost_group": GROUPS.get(kind, _("Part Time and Others")),
				"staff_category": _(category) if category else None,
				"education": _(education) if education else None,
				"average_number": round(average, 2),
				"approved": approved.get((site, kind, category)),
				"base": int(group.base / count),
				"overtime": int(group.overtime / count),
				"other": int(group.other / count),
				"training": round(group.minutes / average) if average else 0,
				"currency": "IRR",
			}
		)
	message = unknown and _(
		"Training without hours is not counted: {0}. Enter Hours of Training on the event."
	).format(", ".join(frappe.utils.escape_html(event) for event in unknown))
	return columns(filters), rows, message or None, None, summary(rows, approvals(filters), supplied)


def check_access(company):
	"""The company itself, or a group viewer of a company above it."""
	user = frappe.session.user
	if frappe.has_permission("Company", "read", company):
		return
	allowed = access.companies(user, HEADCOUNT)
	lft, rgt = frappe.db.get_value("Company", company, ["lft", "rgt"])
	above = frappe.get_all("Company", {"lft": ("<=", lft), "rgt": (">=", rgt)}, pluck="name")
	if not allowed.intersection(above):
		frappe.throw(_("You may not see {0}.").format(company), frappe.PermissionError)


def contracts_of_month(company, month):
	"""The contract of each person on the month's last day of work for the company."""
	found = frappe.get_all(
		"Employment Contract",
		{"company": company, "docstatus": 1, "from_date": ("<=", month.end_date)},
		["employee", "kind", "staff_category", "site", "from_date", "to_date", "ended_on"],
		order_by="from_date asc",
	)
	people = {}
	for contract in found:
		until = min(getdate(contract.ended_on or terms.NEVER), getdate(contract.to_date or terms.NEVER))
		if until >= getdate(month.start_date):
			people[contract.employee] = contract  # the latest one in force wins
	education = dict(
		frappe.get_all(
			"Employee", {"name": ("in", list(people) or [""])}, ["name", "ir_education"], as_list=True
		)
	)
	for employee, contract in people.items():
		contract.education = education.get(employee)
	return list(people.values())


def key_of(contract, by_education):
	return (
		contract.site,
		contract.kind,
		contract.staff_category,
		contract.education if by_education else None,
	)


def add_pay(groups, where, months):
	record, line = frappe.qb.DocType(RECORD), frappe.qb.DocType(LINE)
	found = (
		frappe.qb.from_(line)
		.join(record)
		.on(record.name == line.parent)
		.select(record.employee, record.payroll_month, line.side, line.rule, line.amount)
		.where((line.parenttype == RECORD) & (record.status == ACTIVE) & line.side.isin(COST_SIDES))
		.where(record.payroll_month.isin(months or [""]))
	).run(as_dict=True)
	for row in found:
		key = where.get((row.employee, row.payroll_month))
		if key is None:
			continue
		part = "base" if row.rule == m.BASE else "overtime" if row.rule in OVERTIME else "other"
		groups[key][part] += int(row.amount)


def add_training(groups, where, months):
	"""The minutes of each event go to the group the person was in when it ended. Returns the events without hours."""
	if not months:
		return []
	found, unknown = training.hours(months[0].start_date, months[-1].end_date)
	for employee, day, spent in found:
		month = next((month.name for month in months if month.start_date <= day <= month.end_date), None)
		if key := where.get((employee, month)):
			groups[key].minutes += round(spent * 60)
	return unknown


def labour_supply_cost(filters):
	accounts = frappe.get_all(
		"Payroll Labour Supply Account",
		{"parent": filters.company, "parenttype": "Payroll Company Settings"},
		pluck="account",
	)
	if not accounts:
		return 0
	movement = frappe.db.sql(
		"""select sum(debit - credit) from `tabGL Entry` where company = %s and account in %s and is_cancelled = 0
		and posting_date between %s and %s""",
		(filters.company, tuple(accounts), filters.from_date, filters.to_date),
	)[0][0]
	return int(movement or 0)


def approvals(filters):
	"""{(site, contract kind, staff category): number} of the latest submitted approval of the year."""
	year = PayrollMonth.of(getdate(filters.to_date)).year
	latest = frappe.get_all(
		HEADCOUNT,
		{"company": filters.company, "year": year, "docstatus": 1},
		pluck="name",
		order_by="approved_on desc",
		limit=1,
	)
	result = {}
	for row in frappe.get_all(
		"Headcount Approval Row",
		{"parent": ("in", latest or [""])},
		["site", "contract_kind", "staff_category", "number"],
	):
		key = (row.site, row.contract_kind, row.staff_category)
		result[key] = result.get(key, 0) + int(row.number)
	return result


def summary(rows, approved, supplied):
	average = round(sum(row["average_number"] for row in rows), 2)
	approved_total = sum(approved.values())
	result = [{"label": _("Average Number"), "value": average, "datatype": "Float"}]
	if approved:
		result.append(
			{
				"label": _("Approved"),
				"value": approved_total,
				"datatype": "Int",
				"indicator": "Red" if average > approved_total else "Green",
			}
		)
	if supplied:
		result.append(
			{"label": _("Labour Supply Cost"), "value": supplied, "datatype": "Currency", "currency": "IRR"}
		)
	return result


def columns(filters):
	result = [
		{
			"fieldname": "site",
			"label": _("Work Site"),
			"fieldtype": "Link",
			"options": "Payroll Site",
			"width": 150,
		},
		{"fieldname": "cost_group", "label": _("Cost Group"), "fieldtype": "Data", "width": 140},
		{"fieldname": "contract_kind", "label": _("Contract Kind"), "fieldtype": "Data", "width": 120},
		{"fieldname": "staff_category", "label": _("Staff Category"), "fieldtype": "Data", "width": 120},
	]
	if filters.by_education:
		result.append(
			{"fieldname": "education", "label": _("Highest Education"), "fieldtype": "Data", "width": 130}
		)
	result.append(
		{"fieldname": "average_number", "label": _("Average Number"), "fieldtype": "Float", "width": 110}
	)
	if not filters.by_education:
		result.append({"fieldname": "approved", "label": _("Approved"), "fieldtype": "Int", "width": 90})
	return [
		*result,
		reading.money("base", _("Base Wage per Person and Month")),
		reading.money("overtime", _("Overtime per Person and Month")),
		reading.money("other", _("Other Cost per Person and Month")),
		{
			"fieldname": "training",
			"label": _("Training Minutes per Person"),
			"fieldtype": "Int",
			"width": 130,
		},
	]
