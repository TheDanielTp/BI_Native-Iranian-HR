"""The draft Payroll Posting of a Payroll Entry. Accounting checks and submits it; nothing is posted from here."""

import frappe
from frappe.query_builder.functions import Count, Sum


def find(payroll_entry, docstatus):
	return frappe.db.get_value("Payroll Posting", {"payroll_entry": payroll_entry, "docstatus": docstatus})


def refresh(payroll_entry):
	"""Make or update the draft once every slip of the entry is submitted; returns its name, or None before that."""
	if posted := find(payroll_entry.name, docstatus=1):
		return posted
	if not _complete(payroll_entry):
		return None
	slip = frappe.qb.DocType("Salary Slip")
	totals = (
		frappe.qb.from_(slip)
		.select(Count(slip.name).as_("slips"), Sum(slip.gross_pay).as_("gross"))
		.select(Sum(slip.total_deduction).as_("deductions"), Sum(slip.net_pay).as_("net"))
		.where(slip.payroll_entry == payroll_entry.name)
		.where(slip.docstatus == 1)
	).run(as_dict=True)[0]
	name = find(payroll_entry.name, docstatus=0)
	posting = frappe.get_doc("Payroll Posting", name) if name else frappe.new_doc("Payroll Posting")
	posting.update(
		{
			"company": payroll_entry.company,
			"payroll_month": frappe.db.get_value(
				"Payroll Month", {"company": payroll_entry.company, "start_date": payroll_entry.start_date}
			),
			"payroll_entry": payroll_entry.name,
			"posting_date": payroll_entry.end_date,
			"number_of_slips": totals.slips,
			"total_earnings": totals.gross,
			"total_deductions": totals.deductions,
			"total_net_pay": totals.net,
		}
	)
	# payroll makes the draft, only accounting may change or submit it
	posting.save(ignore_permissions=True)
	return posting.name


def delete(payroll_entry):
	if name := find(payroll_entry, docstatus=0):
		frappe.delete_doc("Payroll Posting", name, ignore_permissions=True)


def _complete(payroll_entry):
	"""Whether every employee of the entry has a submitted slip."""
	submitted = frappe.get_all(
		"Salary Slip", filters={"payroll_entry": payroll_entry.name, "docstatus": 1}, pluck="employee"
	)
	return bool(submitted) and {row.employee for row in payroll_entry.employees} <= set(submitted)
