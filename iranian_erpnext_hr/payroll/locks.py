"""What may still change in a month, by its status.

- **Inputs** (work, single amounts, recalculations to be paid) belong to one month and change only while it is open.
- **Terms** (orders, family, statuses, plans) apply from a date. In a month that is being calculated they mark the salary slip as
  outdated; an approved month has to be sent back first; a filed or closed month never changes, but remembers that it needs a
  recalculation.
- **Work** (leave, attendance, missions, hourly leave, overtime approvals) is summed up by the work summary. Before a month is
  approved it marks the summary as outdated; an approved month has to be sent back first; a filed or closed month remembers
  that it needs a recalculation.
- **Versions** (parameter sets and policies) come from outside, so an approved month accepts them in the same way.
- **Salary slips and their Payroll Entry** are made, submitted and removed by the month itself.
"""

from contextlib import contextmanager
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import get_link_to_form, getdate, now_datetime

from iranian_erpnext_hr.hrms_adapter.switch import is_enabled
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import terms

MONTH = "Payroll Month"
OPEN, INPUTS_APPROVED, CALCULATED = "Open", "Inputs Approved", "Calculated"
APPROVED, POSTED, FILED, CLOSED = "Approved", "Posted", "Filed", "Closed"
IN_WORK = (INPUTS_APPROVED, CALCULATED)
PAID = (APPROVED, POSTED, FILED, CLOSED)
FINAL = (FILED, CLOSED)


def month_on(company, day):
	"""The Payroll Month document of a day: ``name``, ``status`` and dates, or ``None``."""
	start = PayrollMonth.of(day).start
	return frappe.db.get_value(
		MONTH, {"company": company, "start_date": start}, ["name", "status", "start_date"], as_dict=True
	)


def months_since(company, first, last=None):
	filters = {"company": company, "end_date": (">=", first)}
	if last:
		filters["start_date"] = ("<=", last)
	return frappe.get_all(MONTH, filters, ["name", "status", "start_date", "end_date"], order_by="start_date")


# ---- inputs


def check_open(payroll_month, what):
	"""Refuse to change an input of a month that is no longer open."""
	status = frappe.db.get_value(MONTH, payroll_month, "status")
	if status != OPEN:
		frappe.throw(
			_(
				"{0} cannot be changed: the inputs of {1} are approved. Send the month back first; a filed or closed month is corrected with a Payroll Recalculation."
			).format(what, get_link_to_form(MONTH, payroll_month)),
			title=_("Month Is Locked"),
		)


def check_additional_salary(doc, method=None):
	"""Other HRMS documents make Additional Salary. Once submitted it is an input like a Payroll Item Batch."""
	if not is_enabled(doc.company):
		return
	first, last = (doc.from_date, doc.to_date) if doc.is_recurring else (doc.payroll_date, doc.payroll_date)
	for month in months_since(doc.company, getdate(first), getdate(last)):
		if month.status != OPEN:
			check_open(month.name, f"{_(doc.doctype)} {doc.name}")


# ---- terms


def terms_changed(doc, employee, company, first, last=None, never_back=False):
	"""A document with terms of one person was submitted or changed, and applies to these days. ``never_back`` is for what a
	recalculation does not look at, such as deduction plans."""
	flagged = []
	for month in months_since(company, getdate(first), last and getdate(last)):
		if month.status in IN_WORK:
			mark_outdated(month, employee)
		elif month.status in (APPROVED, POSTED) or (never_back and month.status in FINAL):
			refuse(doc, month)
		elif month.status in FINAL:
			remember(month.name, doc, employee)
			flagged.append(month.name)
	tell(flagged)


def refuse(doc, month):
	frappe.throw(
		_("{0} applies to {1}, which is {2}. Send the month back first, or let it apply later.").format(
			f"{_(doc.doctype)} {doc.name}", get_link_to_form(MONTH, month.name), _(month.status)
		),
		title=_("Month Is Locked"),
	)


def order_changed(doc):
	"""An order applies until the day before the next one."""
	later = [
		getdate(row.effective_from)
		for row in terms.orders_of(doc.employee)
		if getdate(row.effective_from) > getdate(doc.effective_from)
	]
	last = min(later) - timedelta(days=1) if later else None
	terms_changed(doc, doc.employee, doc.company, doc.effective_from, last)


def contract_changed(doc):
	"""Only the order decides what is paid, so a contract that is entered late does not touch a paid month."""
	last = getdate(doc.to_date) if doc.to_date else None
	for month in months_since(doc.company, getdate(doc.from_date), last):
		if month.status in IN_WORK:
			mark_outdated(month, doc.employee)


# the dated tables of the employee, and what of a row reaches the calculation
TABLES = (
	("ir_dependants", "from_date", "to_date", ("for_marriage", "for_child")),
	("ir_dependants", "insured_from", "insured_to", ()),
	("ir_insurance_periods", "from_date", "to_date", ("status",)),
	("ir_tax_periods", "from_date", "to_date", ("status",)),
	("ir_tax_reliefs", "from_date", "to_date", ("relief_kind",)),
	("ir_hard_job_periods", "from_date", "to_date", ()),
)


def employee_changed(doc, method=None):
	before = doc.get_doc_before_save()
	if not before or not is_enabled(doc.company):
		return
	for month in months_since(doc.company, getdate(before.date_of_joining)):
		if month.status != OPEN and in_month(before, month) != in_month(doc, month):
			terms_changed(doc, doc.name, doc.company, month.start_date, month.end_date)


def in_month(employee, month):
	"""What the dated rows say about a month. A last day in another month changes nothing here."""
	seen = []
	for table, start, end, fields in TABLES:
		for row in employee.get(table) or []:
			if not row.get(start):
				continue
			first = max(getdate(row.get(start)), month.start_date)
			last = min(getdate(row.get(end) or terms.NEVER), month.end_date)
			values = [row.get(field) or 0 for field in fields]
			if first <= last and (not fields or any(values)):
				seen.append((table, start, str(first), str(last), *map(str, values)))
	return sorted(seen)


# ---- work


def work_changed(doc, employee, company, first, last):
	"""Leave, attendance, a mission, hourly leave or an overtime approval of these days was submitted or cancelled."""
	if not is_enabled(company):
		return
	flagged = []
	for month in months_since(company, getdate(first), getdate(last)):
		if month.status in (APPROVED, POSTED):
			refuse(doc, month)
		elif month.status in FINAL:
			remember(month.name, doc, employee)
			flagged.append(month.name)
		else:
			summaries_outdated(month.name, employee, doc)
			if month.status in IN_WORK:
				mark_outdated(month, employee)
	tell(flagged)


def summaries_outdated(payroll_month, employee, doc):
	"""The submitted work summaries of the month that have a row of the person."""
	summary, row = frappe.qb.DocType("Monthly Work Summary"), frappe.qb.DocType("Monthly Work Row")
	names = (
		frappe.qb.from_(summary)
		.join(row)
		.on(row.parent == summary.name)
		.select(summary.name)
		.distinct()
		.where(
			(summary.payroll_month == payroll_month)
			& (summary.docstatus == 1)
			& (summary.correction == 0)
			& (row.employee == employee)
		)
		.run(pluck=True)
	)
	for name in names:
		frappe.db.set_value(
			"Monthly Work Summary", name, {"outdated": 1, "outdated_by": f"{_(doc.doctype)} {doc.name}"}
		)


# ---- versions


def version_changed(doc):
	"""A parameter set or a policy was submitted or cancelled."""
	if doc.get("company"):
		companies = [doc.company]
	else:
		companies = frappe.get_all("Payroll Company Settings", {"enabled": 1}, pluck="company")
	flagged = []
	for company in companies:
		for month in months_since(company, doc.effective_from):
			if month.status in IN_WORK:
				mark_outdated(month)
			elif month.status in PAID:
				remember(month.name, doc)
				flagged.append(month.name)
	tell(flagged)


# ---- what a month remembers


def tell(flagged):
	if flagged:
		frappe.msgprint(
			_("These months were paid before and need a recalculation: {0}").format(", ".join(flagged)),
			title=_("Earlier Months"),
			indicator="orange",
		)


def mark_outdated(month, employee=None):
	company = frappe.db.get_value(MONTH, month.name, "company")
	filters = {"company": company, "start_date": month.start_date, "docstatus": 0}
	if employee:
		filters["employee"] = employee
	frappe.db.set_value("Salary Slip", filters, "ir_outdated", 1)


def remember(payroll_month, doc, employee=None):
	"""Note that a paid month needs a recalculation, once for each document and person. Nothing is left to do if the document is
	cancelled before that."""
	month = frappe.get_doc(MONTH, payroll_month)
	for row in month.changes:
		if (
			(row.reference_doctype, row.reference_name) == (doc.doctype, doc.name)
			and (row.employee or None) == employee
			and not row.recalculation
		):
			if doc.docstatus == 2:
				month.remove(row)
				month.needs_recalculation = int(any(not entry.recalculation for entry in month.changes))
				save(month)
			return
	month.append(
		"changes",
		{
			"reference_doctype": doc.doctype,
			"reference_name": doc.name,
			"employee": employee,
			"changed_on": now_datetime(),
		},
	)
	month.needs_recalculation = 1
	save(month)


def save(month):
	"""The month changes itself: whoever submits an order or a parameter set needs no right on it."""
	month.flags.own_action = True
	month.save(ignore_permissions=True)


# ---- salary slips


@contextmanager
def own_action(payroll_month):
	"""While a month makes, submits or removes its salary slips."""
	previous, frappe.flags.payroll_month_action = frappe.flags.payroll_month_action, payroll_month
	try:
		yield
	finally:
		frappe.flags.payroll_month_action = previous


def only_by_month(doc, method=None):
	"""Salary slips and Payroll Entries of Iranian payroll come from their Payroll Month.

	One that belongs to no month, made before the company turned Iranian payroll on, may still be cancelled
	and deleted: it would otherwise keep its people out of the month for good.
	"""
	if method in ("before_cancel", "on_trash") and not of_a_month(doc):
		return
	if is_enabled(doc.company) and not frappe.flags.payroll_month_action:
		frappe.throw(
			_("{0} is made, changed and cancelled by the Payroll Month only.").format(_(doc.doctype)),
			title=_("Month Is Locked"),
		)


def of_a_month(doc):
	"""Every slip a Payroll Month makes has a calculation record."""
	if doc.doctype == "Salary Slip":
		return bool(frappe.db.exists("Payroll Calculation Record", {"salary_slip": doc.name}))
	return bool(
		frappe.db.sql(
			"""select 1 from `tabPayroll Calculation Record` record
			join `tabSalary Slip` slip on slip.name = record.salary_slip
			where slip.payroll_entry = %s limit 1""",
			doc.name,
		)
	)
