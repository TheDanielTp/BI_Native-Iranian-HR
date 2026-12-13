"""The work summary proposed from what was recorded during the month (design 12): approved leave, missions, hourly leave,
overtime approvals, attendance and check-ins. A person checks the proposal and submits it; nothing here is final.

Each day of a person is one of: a mission, a day of leave, a rest day or holiday, present, or absent. In this order: a
mission day is never also leave, and leave on a holiday counts only for a leave type that includes holidays.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_datetime, getdate
from rahparvaz.localization.calendar import format_jalali

from iranian_erpnext_hr.attendance import day as d
from iranian_erpnext_hr.attendance import leave
from iranian_erpnext_hr.inputs.times import clock
from iranian_erpnext_hr.inputs.work import MOST_OVERTIME
from iranian_erpnext_hr.personnel import HOURLY, terms

MISSION, PRESENT, ABSENT, REST, HOLIDAY = "Mission", "Present", "Absent", "Rest Day", "Holiday"
CODE = {leave.PAID: "Paid Leave", leave.UNPAID: "Unpaid Leave", leave.BY_SSO: "Paid by the SSO"}
WORKED = ("Present", "Half Day")
NOTE_LENGTH = 140


@dataclass
class Day:
	date: date
	kind: str
	clocked: d.Clocked = field(default_factory=d.Clocked)
	period: str | None = None
	notes: list = field(default_factory=list)


def between(first, last):
	day = getdate(first)
	while day <= getdate(last):
		yield day
		day = add_days(day, 1)


class Recorded:
	"""Everything recorded for one person between two days."""

	def __init__(self, employee, first, last):
		from hrms.hr.utils import get_holidays_for_employee

		self.employee, self.first, self.last = employee, getdate(first), getdate(last)
		self.company = frappe.get_cached_value("Employee", employee, "company")
		# refused without a holiday list: every Friday would be proposed as absence
		self.holidays = {
			getdate(row.holiday_date): cint(row.weekly_off)
			for row in get_holidays_for_employee(employee, first, last)
		}
		self.full_leave, self.half_leave = {}, {}
		self.read_leave()
		self.missions = {
			day
			for row in self.of("Mission Order", "from_date", "to_date", ["from_date", "to_date"])
			for day in between(max(getdate(row.from_date), self.first), min(getdate(row.to_date), self.last))
		}
		self.hourly = self.per_day("Hourly Leave", "leave_date", "minutes")
		self.approved = self.per_day("Overtime Request", "work_date", "minutes")
		self.attendance = {
			getdate(row.attendance_date): row
			for row in frappe.get_all(
				"Attendance",
				{
					"employee": employee,
					"docstatus": 1,
					"attendance_date": ("between", (self.first, self.last)),
				},
				["attendance_date", "status", "in_time", "out_time", "shift"],
			)
		}
		self.checkins = [
			get_datetime(value)
			for value in frappe.get_all(
				"Employee Checkin",
				{
					"employee": employee,
					"time": ("between", (add_days(self.first, -1), add_days(self.last, 2))),
				},
				pluck="time",
				order_by="time",
			)
		]
		self.assignments = frappe.get_all(
			"Shift Assignment",
			{"employee": employee, "docstatus": 1, "status": "Active", "start_date": ("<=", self.last)},
			["shift_type", "start_date", "end_date"],
			order_by="start_date",
		)
		self.default_shift = frappe.get_cached_value("Employee", employee, "default_shift")

	def of(self, doctype, start, end, fields):
		return frappe.get_all(
			doctype,
			{"employee": self.employee, "docstatus": 1, start: ("<=", self.last), end: (">=", self.first)},
			fields,
		)

	def per_day(self, doctype, day_field, value_field):
		found = {}
		for row in frappe.get_all(
			doctype,
			{"employee": self.employee, "docstatus": 1, day_field: ("between", (self.first, self.last))},
			[day_field, value_field],
		):
			day = getdate(row[day_field])
			found[day] = found.get(day, 0) + cint(row[value_field])
		return found

	def read_leave(self):
		for row in frappe.get_all(
			"Leave Application",
			{
				"employee": self.employee,
				"docstatus": 1,
				"status": "Approved",
				"from_date": ("<=", self.last),
				"to_date": (">=", self.first),
			},
			["leave_type", "from_date", "to_date", "half_day", "half_day_date"],
		):
			column = leave.column(row.leave_type)
			with_holidays = frappe.get_cached_value("Leave Type", row.leave_type, "include_holiday")
			half = getdate(row.half_day_date or row.from_date) if row.half_day else None
			for day in between(max(getdate(row.from_date), self.first), min(getdate(row.to_date), self.last)):
				if day in self.holidays and not with_holidays:
					continue
				(self.half_leave if day == half else self.full_leave)[day] = column

	def shift_on(self, day):
		name = next(
			(
				row.shift_type
				for row in reversed(self.assignments)
				if getdate(row.start_date) <= day and (not row.end_date or day <= getdate(row.end_date))
			),
			self.default_shift,
		)
		if not name:
			return None, None
		kind = frappe.get_cached_doc("Shift Type", name)
		start = datetime.combine(day, time()) + to_delta(kind.start_time)
		end = datetime.combine(day, time()) + to_delta(kind.end_time)
		if end <= start:
			end += timedelta(days=1)
		shift = d.Shift(
			start,
			end,
			kind.get("ir_period"),
			cint(kind.late_entry_grace_period) if kind.enable_late_entry_marking else 0,
			cint(kind.early_exit_grace_period) if kind.enable_early_exit_marking else 0,
		)
		# the whole day, so that overtime before and after the shift is seen; a shift that passes midnight reaches into
		# the next morning, and the next day takes only what is left
		midnight = datetime.combine(day, time())
		window = (
			min(midnight, start - timedelta(minutes=cint(kind.begin_check_in_before_shift_start_time))),
			max(
				midnight + timedelta(days=1),
				end + timedelta(minutes=cint(kind.allow_check_out_after_shift_end_time)),
			),
		)
		return shift, window

	def spans_on(self, day, window):
		"""The worked spans of a day, from its attendance or else from its check-ins."""
		found = self.attendance.get(day)
		if found and found.in_time and found.out_time:
			return [(get_datetime(found.in_time), get_datetime(found.out_time))], False
		start, end = window or (
			datetime.combine(day, time()),
			datetime.combine(day + timedelta(days=1), time()),
		)
		taken = [moment for moment in self.checkins if start <= moment <= end]
		self.checkins = [
			moment for moment in self.checkins if moment not in taken
		]  # each check-in counts once
		return d.spans(taken)


def to_delta(value):
	if isinstance(value, timedelta):
		return value
	if isinstance(value, str):
		hours, minutes, *rest = (int(float(part)) for part in value.split(":"))
		return timedelta(hours=hours, minutes=minutes, seconds=rest[0] if rest else 0)
	return timedelta(hours=value.hour, minutes=value.minute)


def days_of(employee, first, last, recorded=None):
	"""[Day] of a person from ``first`` to ``last``."""
	found = recorded or Recorded(employee, first, last)
	needs_approval = cint(
		frappe.get_cached_value("Payroll Company Settings", found.company, "overtime_needs_approval")
	)
	result = []
	for day in between(found.first, found.last):
		shown = format_jalali(day)
		if day in found.missions:
			result.append(Day(day, MISSION))
			continue
		if day in found.full_leave:
			result.append(Day(day, CODE[found.full_leave[day]]))
			continue
		shift, window = found.shift_on(day)
		spans, unpaired = found.spans_on(day, window)
		notes = [_("{0}: a check-in without its pair was left out.").format(shown)] if unpaired else []
		if day in found.holidays:
			kind = REST if found.holidays[day] else HOLIDAY
			result.append(Day(day, kind, d.clocked(spans, rest_day=True), notes=notes))
			continue
		recorded = found.attendance.get(day)
		status = recorded.status if recorded else None
		if status == "Absent" or (not spans and status not in (*WORKED, "Work From Home")):
			if status == "On Leave":
				notes.append(
					_("{0}: on leave in the attendance, without an approved leave application.").format(shown)
				)
			result.append(Day(day, ABSENT, notes=notes))
			continue
		if not spans:  # present by the attendance, without times: the whole shift
			minutes_of_shift = shift.minutes if shift else 0
			result.append(
				Day(day, PRESENT, d.Clocked(worked=minutes_of_shift), shift and shift.period, notes)
			)
			continue
		half = found.half_leave.get(day)
		excused = found.hourly.get(day, 0) + (
			shift.minutes // 2 if shift and half and half != leave.UNPAID else 0
		)
		clocked = d.clocked(spans, shift, excused)
		overtime = clocked.overtime
		if needs_approval and overtime > found.approved.get(day, 0):
			notes.append(
				_("{0}: {1} of overtime worked, {2} approved.").format(
					shown, clock(overtime), clock(found.approved.get(day, 0)) or "0:00"
				)
			)
			overtime = found.approved.get(day, 0)
		if overtime > MOST_OVERTIME:
			notes.append(_("{0}: more than 4 hours of overtime.").format(shown))
		clocked = d.Clocked(clocked.worked, overtime, clocked.night, clocked.shortfall)
		result.append(Day(day, PRESENT, clocked, shift and shift.period, notes))
	return result


def row(employee, first, last):
	"""The values of one row of the work summary, proposed."""
	found = Recorded(employee, first, last)
	days = days_of(employee, first, last, found)

	def count(kind):
		return sum(1 for entry in days if entry.kind == kind)

	def total(kinds, part):
		return sum(getattr(entry.clocked, part) for entry in days if entry.kind in kinds)

	worked_days = [entry for entry in days if entry.kind == PRESENT]
	pattern = d.rotation({entry.period for entry in worked_days})
	notes = [note for entry in days for note in entry.notes]
	contract = terms.contract_on(employee, getdate(first))
	return {
		"days": (getdate(last) - getdate(first)).days + 1,
		"paid_leave": count(CODE[leave.PAID]),
		"unpaid_leave": count(CODE[leave.UNPAID]),
		"sso_paid_days": count(CODE[leave.BY_SSO]),
		"absence": count(ABSENT),
		"mission_days": count(MISSION),
		"overtime": clock(total((PRESENT,), "overtime")),
		"night": clock(total((PRESENT, REST, HOLIDAY), "night")),
		"friday": clock(total((REST,), "worked")),
		"holiday": clock(total((HOLIDAY,), "worked")),
		"shortfall": clock(total((PRESENT,), "shortfall")),
		"hourly_leave": clock(sum(found.hourly.values())),
		"shift": pattern or "",
		"shift_days": sum(1 for entry in worked_days if entry.period) if pattern else 0,
		"worked": clock(total((PRESENT, REST, HOLIDAY), "worked"))
		if contract and contract.kind == HOURLY
		else "",
		"note": "; ".join(notes)[:NOTE_LENGTH],
	}


def people_of(payroll_month, site=None):
	"""``[(employee, site, first, last)]``: every part of the month in which a person belongs to a site, as the work
	summary lists them."""
	from iranian_erpnext_hr.payroll.calculation import jalali
	from iranian_erpnext_hr.snapshot.person import PersonMonth

	month = jalali(payroll_month)
	company = frappe.db.get_value("Payroll Month", payroll_month, "company")
	found = []
	for employee in sorted(terms.people_of_month(company, month)):
		for part in PersonMonth(employee, month).parts():
			if not site or part.terms.site == site:
				found.append((employee, part.terms.site, part.first, part.last))
	return found


@frappe.whitelist()
def payroll_months(txt="", **kwargs):
	"""The months the user may pick, for the month filter of the attendance reports. The HR roles may pick a month without
	opening it, and Frappe tests reading on a link filter first, which leaves a notice on every run; a pick list avoids that."""
	from frappe.desk.search import search_link

	return [
		{"value": row["value"], "label": row["value"]}
		for row in search_link("Payroll Month", txt or "", page_length=60)
	]
