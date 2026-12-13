"""What a payslip shows: everything from the stored calculation, for whoever may see the salary slip."""

import frappe

from iranian_erpnext_hr.engine.result import DEDUCTION, EARNING, EMPLOYER, INFORMATION
from iranian_erpnext_hr.inputs import plans, times
from iranian_erpnext_hr.payroll.calculation import jalali
from iranian_erpnext_hr.records import ACTIVE, DRAFT, RECORD, history, reading, store

HOURS = {
	"overtime_minutes": "Overtime",
	"night_minutes": "Night Work",
	"friday_minutes": "Friday Work",
	"holiday_minutes": "Holiday Work",
	"worked_minutes": "Worked Hours",
	"shortfall_minutes": "Shortfall",
}
DAYS = {
	"paid_days": "Paid Days",
	"unpaid_days": "Unpaid Days",
	"sso_paid_days": "Days Paid by Social Security",
	"mission_days": "Mission Days",
}


def payslip(slip):
	slip.check_permission("read")
	record = frappe.db.get_value(
		RECORD,
		{"salary_slip": slip.name, "status": ("in", (DRAFT, ACTIVE))},
		["name", "payroll_month", "site", "net_pay"],
		as_dict=True,
	)
	if not record:  # a slip of HRMS, or a cancelled one
		return None
	snapshot, result = store.read(record.name)
	month = jalali(record.payroll_month)
	return frappe._dict(
		month=reading.month_title(record.payroll_month),
		site=record.site and frappe.db.get_value("Payroll Site", record.site, "title"),
		net=record.net_pay,
		work=work_of(snapshot),
		earnings=rows_of(result, EARNING),
		deductions=rows_of(result, DEDUCTION),
		employer=rows_of(result, EMPLOYER),
		given=rows_of(result, INFORMATION),
		plans=plans_of(slip.employee, month, snapshot, result),
	)


def work_of(snapshot):
	work = [entry for segment in snapshot.segments for entry in segment.work]
	rows = [(label, sum(getattr(entry, field) for entry in work)) for field, label in DAYS.items()]
	rows += [
		(label, times.clock(sum(getattr(entry, field) for entry in work))) for field, label in HOURS.items()
	]
	return [(label, value) for label, value in rows if value]


def rows_of(result, side):
	return list(result.by_item(side).items())


def plans_of(employee, month, snapshot, result):
	"""Loans and savings after this month, and what did not fit into the pay."""
	rows = []
	for entry in snapshot.deductions:
		plan = frappe.db.exists(plans.PLAN, entry.reference) and frappe.get_doc(plans.PLAN, entry.reference)
		taken = {side: taken_for(result, side, entry.reference) for side in (DEDUCTION, EMPLOYER)}
		row = frappe._dict(item=entry.item, carried=result.carried.get(entry.reference, 0))
		if plan and plan.total:
			row.balance = entry.balance - taken[DEDUCTION]
		elif plan and plan.employer_rule != "None":
			before = history.paid_into(entry.reference, employee, month)
			row.saved = before + sum(taken.values())
			row.since = plan.from_date
		if row.carried or row.balance is not None or row.saved:
			rows.append(row)
	return rows


def taken_for(result, side, reference):
	return sum(
		line.amount
		for line in result.lines
		if line.side == side and line.inputs.get("reference") == reference
	)
