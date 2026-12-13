"""The salary slips of a Payroll Month. HRMS makes all slips of a Payroll Entry or none, and skips some when it submits them; here
every person is tried on their own, and all slips are submitted together. So a month has one Payroll Entry, kept for HRMS."""

import frappe
from frappe import _

from iranian_erpnext_hr.posting import draft

SLIP, ENTRY = "Salary Slip", "Payroll Entry"


def entry_of(month):
	return frappe.db.get_value(
		ENTRY, {"company": month.company, "start_date": month.start_date, "docstatus": 1}
	)


def ensure_entry(month, people):
	"""The submitted Payroll Entry of the month with exactly these people."""
	if not people:
		frappe.throw(_("No employee has to be paid for this month."))
	if name := entry_of(month):
		entry = frappe.get_doc(ENTRY, name)
		for row in [row for row in entry.employees if row.employee not in people]:
			entry.remove(row)
			frappe.db.delete(row.doctype, {"name": row.name})
		for row in details(people - {row.employee for row in entry.employees}):
			entry.append("employees", row).db_insert()
		entry.db_set("number_of_employees", len(entry.employees))
		return entry
	account = frappe.get_cached_value("Company", month.company, "default_payroll_payable_account")
	if not account:
		frappe.throw(_("Enter the default payroll payable account of {0} first.").format(month.company))
	entry = frappe.get_doc(
		{
			"doctype": ENTRY,
			"company": month.company,
			"posting_date": month.end_date,
			"payroll_frequency": "Monthly",
			"start_date": month.start_date,
			"end_date": month.end_date,
			"currency": frappe.get_cached_value("Company", month.company, "default_currency"),
			"exchange_rate": 1,
			"cost_center": frappe.get_cached_value("Company", month.company, "cost_center"),
			"payroll_payable_account": account,
			"employees": details(people),
		}
	).insert()
	return entry.submit()


def details(people):
	return frappe.get_all(
		"Employee",
		{"name": ("in", list(people) or [""])},
		["name as employee", "employee_name", "department", "designation"],
		order_by="name",
	)


def drafts_of(month):
	"""Employee -> draft slip."""
	return {
		row.employee: row
		for row in frappe.get_all(
			SLIP,
			{"company": month.company, "start_date": month.start_date, "docstatus": 0},
			["name", "employee", "ir_outdated"],
		)
	}


def calculate(month, entry, employee, slip=None):
	if slip:
		return frappe.get_doc(SLIP, slip.name).save()
	return frappe.get_doc(
		{
			"doctype": SLIP,
			"employee": employee,
			"company": month.company,
			"posting_date": month.end_date,
			"payroll_frequency": "Monthly",
			"start_date": month.start_date,
			"end_date": month.end_date,
			"currency": entry.currency,
			"exchange_rate": 1,
			"payroll_entry": entry.name,
		}
	).insert()


def delete(name):
	# a Payroll User may not delete a slip; the month does it when a person no longer belongs to it
	frappe.delete_doc(SLIP, name, ignore_permissions=True)


def submit(name):
	slip = frappe.get_doc(SLIP, name)
	# HRMS sends the payslip by e-mail unless it is submitted from a Payroll Entry
	previous, frappe.flags.via_payroll_entry = frappe.flags.via_payroll_entry, True
	try:
		slip.submit()
	finally:
		frappe.flags.via_payroll_entry = previous


def finish_entry(month):
	entry = frappe.get_doc(ENTRY, entry_of(month))
	entry.db_set({"salary_slips_created": 1, "salary_slips_submitted": 1})
	draft.refresh(entry)


def cancel_entry(month):
	frappe.get_doc(ENTRY, entry_of(month)).cancel()


def totals(month):
	"""Of the month's own slips; one made before Iranian payroll was turned on is not counted."""
	slip = frappe.qb.DocType(SLIP)
	record = frappe.qb.DocType("Payroll Calculation Record")
	rows = (
		frappe.qb.from_(slip)
		.join(record)
		.on(record.salary_slip == slip.name)
		.select(slip.name, slip.gross_pay, slip.total_deduction, slip.net_pay)
		.where((record.payroll_month == month.name) & (slip.docstatus < 2))
		.distinct()
	).run(as_dict=True)
	employer = frappe.get_all(
		"Salary Detail",
		{"parent": ("in", [row.name for row in rows] or [""]), "parentfield": "employer_contributions"},
		pluck="amount",
	)
	return {
		"number_of_slips": len(rows),
		"total_earnings": sum(row.gross_pay for row in rows),
		"total_deductions": sum(row.total_deduction for row in rows),
		"total_net": sum(row.net_pay for row in rows),
		"total_employer": sum(employer),
	}
