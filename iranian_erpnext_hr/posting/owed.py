"""What is still owed to a person, from payroll documents only (design 9.2).

Owed per person and month = net pay of the approved records that a submitted slip pays, of a month whose posting is
submitted, less the wages paid and not returned. A month closed as a trial is never posted, so nothing of it is owed here. It does not depend on the account's type; the report "Unpaid Wages" compares it with the
ledger.
"""

import frappe

from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.records import ACTIVE, RECORD

WAGES = "Wages"


def is_posted(payroll_month):
	return bool(frappe.db.exists("Payroll Posting", {"payroll_month": payroll_month, "docstatus": 1}))


def net_pay(company, payroll_month=None, employee=None, before=None):
	"""{(employee, month): net pay} of posted months."""
	record = frappe.qb.DocType(RECORD)
	month = frappe.qb.DocType(locks.MONTH)
	posting = frappe.qb.DocType("Payroll Posting")
	query = (
		frappe.qb.from_(record)
		.join(month)
		.on(month.name == record.payroll_month)
		.join(posting)
		.on((posting.payroll_month == record.payroll_month) & (posting.docstatus == 1))
		.select(record.employee, record.payroll_month, record.net_pay, record.site)
		.where((record.company == company) & (record.status == ACTIVE) & record.salary_slip.isnotnull())
	)
	if payroll_month:
		query = query.where(record.payroll_month == payroll_month)
	if employee:
		query = query.where(record.employee == employee)
	if before:
		query = query.where(month.start_date <= before)
	return {(row.employee, row.payroll_month): row for row in query.run(as_dict=True)}


def paid(company, payroll_month=None, employee=None, leave_out=None):
	"""{(employee, month): wages paid and not returned}."""
	payment = frappe.qb.DocType("Payroll Payment")
	row = frappe.qb.DocType("Payroll Payment Row")
	query = (
		frappe.qb.from_(row)
		.join(payment)
		.on(payment.name == row.parent)
		.select(row.employee, row.payroll_month, row.amount)
		.where(
			(payment.company == company)
			& (payment.docstatus == 1)
			& (payment.kind == WAGES)
			& (row.returned == 0)
		)
	)
	if payroll_month:
		query = query.where(row.payroll_month == payroll_month)
	if employee:
		query = query.where(row.employee == employee)
	if leave_out:
		query = query.where(payment.name != leave_out)
	totals = {}
	for found in query.run(as_dict=True):
		key = (found.employee, found.payroll_month)
		totals[key] = totals.get(key, 0) + int(found.amount)
	return totals


def owed(company, payroll_month=None, employee=None, leave_out=None):
	"""{(employee, month): frappe._dict(net, paid, owed, site)}."""
	nets = net_pay(company, payroll_month, employee)
	payments = paid(company, payroll_month, employee, leave_out)
	result = {}
	for key, record in nets.items():
		done = payments.get(key, 0)
		result[key] = frappe._dict(
			net=int(record.net_pay), paid=done, owed=int(record.net_pay) - done, site=record.site
		)
	return result
