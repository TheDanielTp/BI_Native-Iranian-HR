"""Rows with a first and a last day. A row without a last day goes on."""

from datetime import timedelta
from itertools import pairwise

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.localization.calendar import format_jalali

from iranian_erpnext_hr.payroll.month import PayrollMonth


def covers(row, day, start="from_date", end="to_date"):
	return bool(
		row.get(start)
		and getdate(row.get(start)) <= day
		and (not row.get(end) or getdate(row.get(end)) >= day)
	)


def row_on(rows, day):
	"""The row of a day, for rows that do not overlap."""
	return next((row for row in rows if covers(row, day)), None)


def change_days(rows, start="from_date", end="to_date"):
	"""The first day of every row, and the day after its last one."""
	for row in rows:
		if row.get(start):
			yield getdate(row.get(start))
		if row.get(end):
			yield getdate(row.get(end)) + timedelta(days=1)


def check_order(row, label, start="from_date", end="to_date"):
	if row.get(start) and row.get(end) and getdate(row.get(end)) < getdate(row.get(start)):
		frappe.throw(_("{0}: the last day is before the first day.").format(label))


def check_no_overlap(rows, label):
	"""At most one row for every day."""
	for row in rows:
		check_order(row, label)
	rows = sorted(rows, key=lambda row: getdate(row.from_date))
	for earlier, later in pairwise(rows):
		if not earlier.to_date or getdate(earlier.to_date) >= getdate(later.from_date):
			frappe.throw(
				_(
					"{0}: the rows from {1} and from {2} overlap. Enter the last day of the earlier one."
				).format(label, format_jalali(earlier.from_date), format_jalali(later.from_date))
			)


def check_whole_months(rows, label):
	for row in rows:
		first, last = getdate(row.from_date), getdate(row.to_date) if row.to_date else None
		if first != PayrollMonth.of(first).start or (last and last != PayrollMonth.of(last).end):
			frappe.throw(_("{0}: begin and end with a Jalali month.").format(label))
