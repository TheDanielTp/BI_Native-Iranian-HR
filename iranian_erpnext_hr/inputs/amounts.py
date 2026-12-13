"""Single amounts of a month: the rows of Payroll Item Batches, and Additional Salary that other HRMS documents make."""

import frappe

from iranian_erpnext_hr.engine import model as m

BATCH = "Payroll Item Batch"
ALREADY_PAID = "Already Paid or Given"


def amounts_of(employee, payroll_month, month, home):
	"""``(given, deductions)`` for the engine. ``home`` is the site of an amount without one."""
	given, deductions = [], []
	for row in (*batch_rows(employee, payroll_month), *additional_salaries(employee, month)):
		if component_type(row.salary_component) == "Deduction":
			deductions.append(m.Deduction(row.reference, row.salary_component, m.OTHER, int(row.amount)))
		else:
			site = row.site or home
			given.append(
				m.Given(
					row.salary_component,
					int(row.amount),
					site,
					frappe.get_cached_value("Payroll Site", site, "workshop"),
					already_paid=bool(row.already_paid),
					source=row.source,
				)
			)
	return tuple(given), tuple(deductions)


def component_type(name):
	return frappe.get_cached_value("Salary Component", name, "type")


def batch_rows(employee, payroll_month):
	batches = {
		entry.name: entry
		for entry in frappe.get_all(
			BATCH, {"payroll_month": payroll_month, "docstatus": 1}, ["name", "mode"], order_by="name"
		)
	}
	for row in frappe.get_all(
		"Payroll Item Batch Row",
		{"parent": ("in", list(batches) or [""]), "employee": employee},
		["parent", "idx", "salary_component", "amount", "site"],
		order_by="parent, idx",
	):
		row.update(
			source=row.parent,
			reference=f"{row.parent}/{row.idx}",
			already_paid=batches[row.parent].mode == ALREADY_PAID,
		)
		yield row


def additional_salaries(employee, month):
	for row in frappe.get_all(
		"Additional Salary",
		filters={"employee": employee, "docstatus": 1, "disabled": 0},
		or_filters=[["payroll_date", "between", [month.start, month.end]], ["is_recurring", "=", 1]],
		fields=["name", "salary_component", "amount", "is_recurring", "from_date", "to_date"],
		order_by="name",
	):
		if row.is_recurring and not (row.from_date <= month.end and row.to_date >= month.start):
			continue
		row.update(source=row.name, reference=f"{row.name}/{month}" if row.is_recurring else row.name)
		yield row
