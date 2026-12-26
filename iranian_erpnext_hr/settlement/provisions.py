"""Provisions for Eid, severance and unused leave (design 11.2).

A provision works out each person's whole liability on its date, with the rules of a settlement, and posts the
difference from what is provided. What is provided is the liability of the person's last provision of the kind, less
what posted settlements took from that provision. So the provision account always ends at the liability of the last
provision, and a raise or a correction is caught up by the next one.
"""

import frappe
from frappe import _
from frappe.utils import getdate

from iranian_erpnext_hr.engine import law
from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine import settlement as s
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import FEES, LABOUR_SUPPLY, terms
from iranian_erpnext_hr.posting import accounts as a
from iranian_erpnext_hr.posting import month as posting
from iranian_erpnext_hr.posting import vouchers as v
from iranian_erpnext_hr.problems import own_messages
from iranian_erpnext_hr.settlement import PROVISION, SETTLEMENT, TERMINATION
from iranian_erpnext_hr.settlement import case as c
from iranian_erpnext_hr.snapshot import choices, messages

RULE = {"Eid": m.EID, "Severance": m.SEVERANCE, "Unused Leave": m.LEAVE_PAY}
SETTING = {"Eid": "eid_provision", "Severance": "severance_provision", "Unused Leave": "leave_provision"}
USED = {
	"Eid": "eid_provision_used",
	"Severance": "severance_provision_used",
	"Unused Leave": "leave_provision_used",
}
KIND_OF_RULE = {rule: kind for kind, rule in RULE.items()}
MONTHLY, YEARLY, OFF = "Monthly", "Yearly", "Off"


def setting(company, kind):
	return frappe.get_cached_value("Payroll Company Settings", company, SETTING[kind]) or OFF


FROM = {"Eid": "eid_provision", "Severance": "severance_provision", "Unused Leave": "leave_provision"}


def last_provision(employee, kind, day, leave_out=None):
	"""``(name, liability)`` of the person's last submitted provision of the kind on or before the day."""
	row, parent = frappe.qb.DocType("Payroll Provision Row"), frappe.qb.DocType(PROVISION)
	found = (
		frappe.qb.from_(row)
		.join(parent)
		.on(parent.name == row.parent)
		.select(parent.name, row.liability)
		.where((parent.docstatus == 1) & (parent.kind == kind) & (row.employee == employee))
		.where((parent.provision_date <= getdate(day)) & (parent.name != (leave_out or "")))
		.orderby(parent.provision_date, order=frappe.qb.desc)
		.limit(1)
	).run()
	return (found[0][0], int(found[0][1])) if found else (None, 0)


def used_from(employee, kind, provision):
	"""What posted settlements took from one provision."""
	rows = frappe.get_all(
		SETTLEMENT, {"employee": employee, "docstatus": 1, FROM[kind]: provision}, [USED[kind]]
	)
	return sum(int(row[USED[kind]] or 0) for row in rows)


def provided(employee, kind, day, leave_out=None):
	"""``(amount, provision)``: what the provision holds for a person on a day, and which provision holds it."""
	name, liability = last_provision(employee, kind, day, leave_out)
	return (max(liability - used_from(employee, kind, name), 0), name) if name else (0, None)


def usage(settlement):
	"""{rule: (amount, provision)} a settlement takes from the provisions when it is posted."""
	found = {}
	for row in settlement.lines:
		kind = KIND_OF_RULE.get(row.rule)
		if kind and setting(settlement.company, kind) != OFF:
			found[row.rule] = found.get(row.rule, 0) + int(row.amount)
	result = {}
	for rule, amount in found.items():
		held, name = provided(settlement.employee, KIND_OF_RULE[rule], settlement.settlement_date)
		if held:
			result[rule] = (min(amount, held), name)
	return result


def amounts_of(used):
	return {rule: amount for rule, (amount, _name) in used.items()}


def remember_usage(settlement, used):
	values = {}
	for kind, rule in RULE.items():
		amount, name = used.get(rule, (0, None))
		values.update({USED[kind]: amount, FROM[kind]: name})
	settlement.db_set(values)


# ---- the provision document


def check(doc):
	mode = setting(doc.company, doc.kind)
	day = getdate(doc.provision_date)
	if mode == OFF:
		frappe.throw(_("The settings of {0} keep no provision for {1}.").format(doc.company, _(doc.kind)))
	if mode == MONTHLY and day != PayrollMonth.of(day).end:
		frappe.throw(_("A monthly provision is made on the last day of a month."))
	if mode == YEARLY:
		from erpnext.accounts.utils import get_fiscal_year

		if day != getdate(get_fiscal_year(day, company=doc.company)[2]):
			frappe.throw(_("A yearly provision is made on the last day of the fiscal year."))


def people(doc):
	"""Who is employed on the day, and who left with something still provided."""
	day = getdate(doc.provision_date)
	contracts = frappe.get_all(
		"Employment Contract",
		{"company": doc.company, "docstatus": 1, "from_date": ("<=", day)},
		pluck="employee",
		distinct=True,
	)
	found = {employee: None for employee in contracts if under_labour_code(employee, day)}
	row, parent = frappe.qb.DocType("Payroll Provision Row"), frappe.qb.DocType(PROVISION)
	for (employee,) in (
		frappe.qb.from_(row)
		.join(parent)
		.on(parent.name == row.parent)
		.select(row.employee)
		.distinct()
		.where((parent.docstatus == 1) & (parent.kind == doc.kind) & (parent.company == doc.company))
	).run():
		found.setdefault(employee, None)
	return sorted(found)


def under_labour_code(employee, day):
	"""A contract in force on the day that payroll pays under the Labour Code: not fees, not a supplier's worker."""
	contract = terms.contract_on(employee, getdate(day))
	return bool(contract) and contract.kind not in (*FEES, LABOUR_SUPPLY)


def calculate(doc):
	"""Rows and problems of a provision."""
	rule = RULE[doc.kind]
	rows, problems = [], []
	for employee in people(doc):
		before = provided(employee, doc.kind, doc.provision_date, doc.name)[0]
		try:
			if not under_labour_code(employee, doc.provision_date):
				liability, working, site = 0, _("Has left the company."), None
			else:
				with own_messages():  # a refusal is listed as a problem, not shown once more
					liability, working, site = person(doc, employee, rule)
		except (CalculationError, frappe.ValidationError) as error:
			name = frappe.db.get_value("Employee", employee, "employee_name")
			text = (
				messages.text(error.message, *error.values)
				if isinstance(error, CalculationError)
				else str(error)
			)
			problems.append(f"{name}: {text}")
			continue
		if liability or before:
			rows.append(
				{
					"employee": employee,
					"site": site,
					"liability": liability,
					"provided": before,
					"difference": liability - before,
					"working": working,
				}
			)
	return rows, problems


def person(doc, employee, rule):
	leave = None
	if rule == m.LEAVE_PAY:
		leave = c.leave_balance(employee, doc.company, doc.provision_date)
		if leave is None:
			raise CalculationError(
				"The leave balance is not known. Name the yearly leave type in the settings."
			)
	found, facts = c.case(employee, doc.company, doc.provision_date, TERMINATION, law.CONTRACT_END, leave)
	amount = s.liability(found, rule)
	working = {
		m.SEVERANCE: _("{0} days of service").format(facts.service_days + facts.group_service_days),
		m.EID: _("{0} months").format("%g" % round(facts.eid_months, 2)),
		m.LEAVE_PAY: _("{0} days of leave").format(leave),
	}[rule]
	return amount, working, facts.site


def build_posting(doc):
	"""([voucher rows], problems) of a provision: the expense on the site, the liability without one."""
	resolver = a.Accounts(doc.company)
	tafsili = v.Tafsili(doc.company)
	component = item_of(doc)
	splits = posting.Splits()
	people_rows = []
	for row in doc.rows:
		if not row.difference:
			continue
		site = row.site or frappe.get_cached_value("Payroll Company Settings", doc.company, "default_site")
		expense = resolver.find(site, a.DEBIT, a.PROVISION_EXPENSE, component)
		liability = resolver.find(site, a.CREDIT, a.PROVISION_LIABILITY, component)
		if not (expense and liability):
			continue
		rows = v.Rows()
		amount = int(row.difference)
		split = splits.of(row.employee, day=doc.provision_date)
		for target, debit, credit, cost in ((expense, amount, 0, True), (liability, 0, amount, False)):
			if debit < 0 or credit < 0:
				debit, credit = -credit, -debit
			# the expense goes to the site's cost center, or by the person's cost split (design 15.4, P4)
			posting.add(
				rows, resolver, tafsili, target, debit, credit, site, row.employee, _(doc.kind), cost, split
			)
		people_rows.append(rows)
	if resolver.problems:
		return [], list(resolver.problems)
	return [list(rows.lines()) for rows in v.group(people_rows)], []


def item_of(doc):
	policy = c.policy_doc(doc.company, doc.provision_date)
	rule = RULE[doc.kind]
	return next((row.salary_component for row in policy.items if choices.RULES[row.rule] == rule), None)
