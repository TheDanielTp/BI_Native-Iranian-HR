"""What a month deducts for others: for each payee, what was taken, what the employer adds, and what is left."""

import frappe
from frappe import _

from iranian_erpnext_hr.inputs import plans
from iranian_erpnext_hr.payroll.calculation import jalali
from iranian_erpnext_hr.records import CARRIED, reading

COLUMN_OF = {"Deduction": "deducted", "Employer": "employer_share", CARRIED: "carried"}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	month = reading.month_of(filters)
	rows = []
	for record in reading.records_of(month.name):
		found = {}
		for line in record.lines:
			if line.reference and line.side in COLUMN_OF:
				amounts = found.setdefault(line.reference, {"item": line.salary_component})
				column = COLUMN_OF[line.side]
				amounts[column] = amounts.get(column, 0) + line.amount
		for reference, amounts in found.items():
			row = {
				**reading.person_fields(record),
				**amounts,
				**plan_of(reference, amounts, jalali(month.name)),
			}
			if filters.deduction_type in (None, "", row.get("deduction_type")) and filters.payee in (
				None,
				"",
				row.get("payee"),
			):
				rows.append(row)
	rows.sort(key=lambda row: (row.get("payee") or "", row.get("deduction_type") or "", row["employee_name"]))
	return columns(), rows


def plan_of(reference, amounts, month):
	if not frappe.db.exists(plans.PLAN, reference):  # a single amount of a batch
		return {}
	plan = frappe.get_cached_doc(plans.PLAN, reference)
	kind = frappe.get_cached_doc(plans.TYPE, plan.deduction_type)
	before = plans.balance_of(plan, month)
	return {
		"plan": reference,
		"deduction_type": plan.deduction_type,
		"payee": kind.payee,
		"item": kind.deduction_item,
		"reference_number": plan.reference_number,
		"balance": None if before is None else before - amounts.get("deducted", 0),
	}


def columns():
	return [
		{
			"fieldname": "payee",
			"label": _("Payee"),
			"fieldtype": "Link",
			"options": "Supplier",
			"width": 160,
		},
		{"fieldname": "item", "label": _("Pay Item"), "fieldtype": "Data", "width": 160},
		*reading.person_columns(),
		{
			"fieldname": "plan",
			"label": _("Deduction Plan"),
			"fieldtype": "Link",
			"options": plans.PLAN,
			"width": 180,
		},
		{
			"fieldname": "reference_number",
			"label": _("Number of the Loan or Policy"),
			"fieldtype": "Data",
			"width": 130,
		},
		reading.money("deducted", _("Deducted")),
		reading.money("employer_share", _("Employer Share")),
		reading.money("carried", _("Carried to the Next Month")),
		reading.money("balance", _("Balance after the Month")),
	]
