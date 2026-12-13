"""Everybody's pay of a month, item by item."""

import frappe
from frappe import _

from iranian_erpnext_hr.payroll.calculation import jalali
from iranian_erpnext_hr.records import reading
from iranian_erpnext_hr.snapshot import versions

SIDES = ("Earning", "Deduction", "Employer", "Information")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	month = reading.month_of(filters)
	records = reading.records_of(month.name, filters.site)
	days = dict(
		frappe.get_all(
			"Salary Slip",
			{"name": ("in", [record.salary_slip for record in records] or [""])},
			["name", "payment_days"],
			as_list=True,
		)
	)
	items = items_of(month, records)
	rows = []
	for record in records:
		row = {**reading.person_fields(record), "days": days.get(record.salary_slip)}
		for line in record.lines:
			if field := items.get((line.side, line.salary_component)):
				row[field] = row.get(field, 0) + line.amount
		row.update(
			{
				"total_earnings": record.total_earnings,
				"total_deductions": record.total_deductions,
				"net_pay": record.net_pay,
				"total_employer": record.total_employer,
			}
		)
		rows.append(row)
	return columns(items), rows


def items_of(month, records):
	"""``{(side, pay item): column}`` of what the month has, in the order of the payroll policy."""
	policy = versions.policy_of(month.company, jalali(month.name))
	order = [row.salary_component for row in frappe.get_cached_doc(versions.POLICY, policy).items]
	found = {(line.side, line.salary_component) for record in records for line in record.lines}

	def place(key):
		side, item = key
		return SIDES.index(side), order.index(item) if item in order else len(order), item

	keys = sorted((key for key in found if key[0] in SIDES), key=place)
	return {key: f"item_{number}" for number, key in enumerate(keys)}


def columns(items):
	def of_side(side):
		return [reading.money(field, _(item)) for (kind, item), field in items.items() if kind == side]

	given = of_side("Information")
	for column in given:
		column["label"] = _("{0} (Already Given)").format(column["label"])
	return [
		*reading.person_columns(),
		{"fieldname": "days", "label": _("Paid Days"), "fieldtype": "Int", "width": 80},
		*of_side("Earning"),
		reading.money("total_earnings", _("Total Earnings"), 140),
		*of_side("Deduction"),
		reading.money("total_deductions", _("Total Deductions"), 140),
		reading.money("net_pay", _("Net Pay"), 140),
		*of_side("Employer"),
		reading.money("total_employer", _("Employer Cost on Top"), 140),
		*given,
	]
