"""What earlier months say about this one: the tax year, the rounding, what is still to be deducted, and how a month was insured
and taxed. Only approved salary slips count, and for the tax year also approved settlements."""

from fractions import Fraction

import frappe
from frappe import _
from frappe.utils import getdate

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.records import ACTIVE, CARRIED, LINE, RECORD, store

MONTH, OPENING = "Payroll Month", "Payroll Opening Balance"


def records_of(employee, since=None, before=None, settlements=False):
	"""``[(PayrollMonth, record name)]`` of the approved slips, oldest first; with ``settlements`` also of settlements."""
	record, month = frappe.qb.DocType(RECORD), frappe.qb.DocType(MONTH)
	query = (
		frappe.qb.from_(record)
		.join(month)
		.on(month.name == record.payroll_month)
		.select(month.start_date, record.name)
		.where((record.employee == employee) & (record.status == ACTIVE))
		.orderby(month.start_date)
	)
	slip = record.salary_slip.isnotnull() & (record.salary_slip != "")
	if settlements:
		slip = slip | (record.settlement.isnotnull() & (record.settlement != ""))
	query = query.where(slip)
	if since:
		query = query.where(month.start_date >= since)
	if before:
		query = query.where(month.start_date < before)
	return [(PayrollMonth.of(start), name) for start, name in query.run()]


def opening(employee, year):
	"""The balances a person brought into the system during a tax year."""
	first, last = PayrollMonth(year, 1).tax_year
	name = frappe.db.get_value(
		OPENING, {"employee": employee, "docstatus": 1, "from_date": ("between", (first, last))}
	)
	return frappe.get_cached_doc(OPENING, name) if name else None


def check_opening(employee, company, month):
	"""A company that starts during the tax year has to say what was paid and taxed before."""
	first = frappe.db.get_value(MONTH, {"company": company}, "start_date", order_by="start_date asc")
	first = PayrollMonth.of(first) if first else month
	if first.month == 1 or first.year != month.year or opening(employee.name, month.year):
		return
	if getdate(employee.date_of_joining) < first.start:
		frappe.throw(
			_(
				"{0} was employed before {1}. Enter a Payroll Opening Balance for the tax year, also if everything is zero."
			).format(employee.employee_name, first)
		)


def year_before(employee, month):
	return year_until(employee, month.year, month)


def year_until(employee, year, until):
	"""What the approved months before ``until`` paid for a tax year. Only months with this employer as the main one are taxed
	together; the limits of Eid and benefits in kind are used by all."""
	start = opening(employee, year)
	months = Fraction(repr(float(start.tax_months or 0))).limit_denominator(1000) if start else Fraction(0)
	taxable, tax, eid, non_cash = (
		int((start.get(field) if start else 0) or 0)
		for field in ("taxable", "tax", "eid_exempt", "non_cash_exempt")
	)
	for month, name in records_of(employee, PayrollMonth(year, 1).start, until.start, settlements=True):
		snapshot, result = store.read(name)
		if month.year == year:
			eid += result.eid_exempt
			non_cash += result.non_cash_exempt
			if snapshot.tax_status == m.MAIN_EMPLOYER:
				months += Fraction(result.tax_months)
				taxable += result.taxable
				tax += result.tax
		for entry in result.taxed_earlier:
			if entry.year == year:
				taxable += entry.taxable
				tax += entry.tax
	return m.YearBefore(months, taxable, tax, eid, non_cash)


def rounding_brought(employee, month):
	if records := records_of(employee, before=month.start):
		return store.read(records[-1][1])[1].rounding_carried
	start = opening(employee, month.year)
	return int(start.rounding or 0) if start else 0


# ---- deductions


def _lines_of_references(employee, before=None):
	line, record, month = (frappe.qb.DocType(name) for name in (LINE, RECORD, MONTH))
	query = (
		frappe.qb.from_(line)
		.join(record)
		.on(record.name == line.parent)
		.join(month)
		.on(month.name == record.payroll_month)
		.select(line.side, line.reference, line.salary_component, line.amount, month.start_date)
		.where((record.employee == employee) & (record.status == ACTIVE))
		.where(line.side.isin(["Deduction", "Employer", CARRIED]) & (line.reference != ""))
		.orderby(month.start_date)
	)
	if before:
		query = query.where(month.start_date < before.start)
	return query.run(as_dict=True)


def carried(employee, month):
	"""Reference -> the line with what did not fit, as the last month with this deduction left it."""
	last = {}
	for line in _lines_of_references(employee, month):
		if line.side == "Employer":
			continue
		if line.reference not in last or last[line.reference].start_date < line.start_date:
			last[line.reference] = line
		elif line.side == CARRIED:
			last[line.reference] = line
	return {reference: line for reference, line in last.items() if line.side == CARRIED}


def deducted(reference, employee, before=None):
	return sum(
		int(line.amount)
		for line in _lines_of_references(employee, before)
		if line.reference == reference and line.side == "Deduction"
	)


def has_lines(reference, employee, before):
	"""Whether an approved month before this one took or carried something for it."""
	return any(line.reference == reference for line in _lines_of_references(employee, before))


def paid_into(reference, employee, before):
	"""Both shares of a plan in the approved months before this one."""
	return sum(
		int(line.amount)
		for line in _lines_of_references(employee, before)
		if line.reference == reference and line.side != CARRIED
	)


# ---- how an earlier month was settled


def settled_insurance(employee, earlier, workshop, before):
	"""What was insured for an earlier month by its own slip and by later ones, up to a month."""
	total = {"insurable": 0, "employee": 0, "employer": 0, "unemployment": 0}
	for month, name in records_of(employee, earlier.start, before.start):
		_snapshot, result = store.read(name)
		entries = [
			entry
			for entry in result.insured_earlier
			if (entry.year, entry.month, entry.workshop) == (*earlier, workshop)
		]
		if month == earlier and workshop in result.insured:
			entries.append(result.insured[workshop])
		for entry in entries:
			for key in total:
				total[key] += getattr(entry, key)
	return m.Contributions(**total)


def settled_tax(employee, earlier, before, year_to_date):
	"""``(taxable, tax, months)`` of an earlier month, from its own slip and later ones. Year to date, the year is the unit."""
	if year_to_date:
		year = year_until(employee, earlier.year, before)
		return year.taxable, year.tax, year.months
	taxable = tax = 0
	months = None
	for month, name in records_of(employee, earlier.start, before.start):
		_snapshot, result = store.read(name)
		if month == earlier:
			taxable, tax, months = taxable + result.taxable, tax + result.tax, Fraction(result.tax_months)
		for entry in result.taxed_earlier:
			if (entry.year, entry.month) == tuple(earlier):
				taxable, tax = taxable + entry.taxable, tax + entry.tax
	return taxable, tax, months


def same_month(employee, payroll_month, leave_out=None, slips=True):
	"""What other approved payments of the month were taxed with: settlements, and with ``slips`` the slip."""
	found = frappe.get_all(
		RECORD,
		filters={"employee": employee, "payroll_month": payroll_month, "status": ACTIVE},
		fields=["name", "salary_slip", "settlement"],
	)
	taxable = tax = 0
	months = None
	for row in found:
		if row.settlement and row.settlement != leave_out:
			result = store.read(row.name)[1]
		elif slips and row.salary_slip:
			result = store.read(row.name)[1]
			months = Fraction(result.tax_months)
		else:
			continue
		taxable, tax = taxable + result.taxable, tax + result.tax
	return m.SameMonth(taxable=taxable, tax=tax, months=months)
