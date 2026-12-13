"""What is different from the month before, for whoever approves the month."""

import frappe
from frappe import _
from frappe.utils import cint

from iranian_erpnext_hr.payroll import run
from iranian_erpnext_hr.records import reading

PAY = ("Earning", "Deduction")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	month = reading.month_of(filters)
	limit = cint(filters.limit)
	previous = run.other(month, -1)
	before = {record.employee: record for record in reading.records_of(previous.name)} if previous else {}
	rows = []
	for record in reading.records_of(month.name, filters.site):
		old = before.pop(record.employee, None)
		remarks = [*compared(old, record, limit), *alone(record)] if old or not previous else []
		if previous and not old:
			remarks = [_("New in this month"), *alone(record)]
		if remarks or filters.everybody:
			rows.append(row_of(record, old, record, remarks))
	# whoever moved to another site is not gone
	here = {record.employee for record in reading.records_of(month.name)}
	for old in before.values():
		if old.employee not in here and filters.site in (None, "", old.site):
			rows.append(row_of(old, old, None, [_("No longer paid")]))
	return columns(), rows


def row_of(person, old, new, remarks):
	before, now = (record.net_pay if record else 0 for record in (old, new))
	return {
		**reading.person_fields(person),
		"before": before,
		"now": now,
		"change": now - before,
		"percent": (now - before) * 100 / before if before and new else None,
		"remarks": "; ".join(remarks),
	}


def compared(old, new, limit):
	if not old:
		return
	if above(old.net_pay, new.net_pay, limit):
		yield _("The net pay changed")
	before, now = amounts(old), amounts(new)
	for key in dict.fromkeys([*now, *before]):
		if above(before.get(key, 0), now.get(key, 0), limit):
			yield f"{_(key[1])}: {before.get(key, 0):,.0f} → {now.get(key, 0):,.0f}"


def above(before, now, limit):
	"""Something new or gone always counts."""
	if not before or not now:
		return bool(before or now)
	return abs(now - before) * 100 > limit * abs(before)


def amounts(record):
	total = {}
	for line in record.lines:
		if line.side in PAY:
			key = (line.side, line.salary_component)
			total[key] = total.get(key, 0) + line.amount
	return total


def alone(record):
	"""What to look at, also without another month."""
	if not record.net_pay:
		yield _("Nothing is paid")
	_snapshot, result = reading.result_of(record)
	for workshop, insured in result.insured.items():
		if insured.insurable > insured.base:
			yield _("Above the insurance ceiling in {0}").format(workshop)
	yield from (record.notes or "").splitlines()  # no contract, a deduction that is carried


def columns():
	return [
		*reading.person_columns(),
		reading.money("before", _("Net Pay of the Month Before"), 150),
		reading.money("now", _("Net Pay"), 150),
		reading.money("change", _("Difference"), 140),
		{"fieldname": "percent", "label": _("Difference (%)"), "fieldtype": "Percent", "width": 90},
		{"fieldname": "remarks", "label": _("Remarks"), "fieldtype": "Data", "width": 600},
	]
