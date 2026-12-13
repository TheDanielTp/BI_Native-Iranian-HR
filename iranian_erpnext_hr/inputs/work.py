"""From the rows of the Monthly Work Summaries to the work the engine needs, part by part of the month."""

from dataclasses import replace

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.localization.calendar import format_jalali

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.inputs.times import minutes

SUMMARY = "Monthly Work Summary"
SHIFTS = {
	"Morning and Evening": m.MORNING_EVENING,
	"Morning, Evening and Night": m.ALL_THREE,
	"Night with Morning or Evening": m.WITH_NIGHT,
}
# what can be moved between parts with the same wage, and what needs to know its days
HOURS = ("overtime", "night", "friday", "holiday", "shortfall")
DAYS = ("unpaid_leave", "absence", "sso_paid_days", "mission_days", "shift_days", "insured_days")
MOST_OVERTIME = 4 * 60  # a day; Labour Code Art. 59


def rows_of(employee, payroll_month, corrected=False):
	"""The submitted rows of a person with their site. With ``corrected`` the last correction of a site replaces its rows."""
	summaries = frappe.get_all(
		SUMMARY,
		{"payroll_month": payroll_month, "docstatus": 1, **({} if corrected else {"correction": 0})},
		["name", "site", "correction"],
		order_by="creation",
	)
	rows = frappe.get_all(
		"Monthly Work Row",
		{"parent": ("in", [entry.name for entry in summaries] or [""]), "employee": employee},
		["*"],
		order_by="idx",
	)
	by_site = {}
	for summary in summaries:
		own = [frappe._dict(row, site=summary.site) for row in rows if row.parent == summary.name]
		if own:
			by_site[summary.site] = own if summary.correction else [*by_site.get(summary.site, []), *own]
	return [row for own in by_site.values() for row in own]


class WorkOfPerson:
	"""The work rows of each part. The engine checks that their days add up to the part."""

	def __init__(self, person, parts, rows):
		self.person, self.parts = person, parts
		self.work = {part.first: [] for part in parts}
		for row in rows:
			self.place(row)

	def __call__(self, part):
		return tuple(self.work[part.first])

	def place(self, row):
		first = getdate(row.from_date or self.person.month.start)
		last = getdate(row.to_date or self.person.month.end)
		pieces = [
			(part, (min(last, part.last) - max(first, part.first)).days + 1)
			for part in self.parts
			if part.first <= last and part.last >= first
		]
		length = (last - first).days + 1
		if sum(days for _part, days in pieces) != length:
			if row.days:
				frappe.throw(
					_("{0} is not employed on every day from {1} to {2}.").format(
						self.name, format_jalali(first), format_jalali(last)
					)
				)
			return
		if len(pieces) == 1:
			self.add(row, pieces[0][0], row.days)
			return
		if row.days != length or row.worked or any(row.get(field) for field in DAYS):
			self.ask_for_dates(pieces)
		hours_in = None
		if any(row.get(field) for field in HOURS):
			if not self.same_wage([part for part, _days in pieces]):
				self.ask_for_dates(pieces)
			hours_in = max(pieces, key=lambda piece: piece[1])[0]
		plain = frappe._dict(site=row.site)
		for part, days in pieces:
			self.add(row if part is hours_in else plain, part, days)

	@property
	def name(self):
		return self.person.employee.employee_name

	def ask_for_dates(self, pieces):
		frappe.throw(
			_(
				"The terms of {0} change on {1}. Enter a row of its own for the days before and after, with its leave and hours."
			).format(self.name, ", ".join(format_jalali(part.first) for part, _days in pieces[1:]))
		)

	def same_wage(self, parts):
		"""Whether an hour is worth the same in all parts. The family only counts if it is part of the wage an hour is worked
		out from."""
		policy = self.person.policy
		family = policy.premium_base != m.TOTAL_WAGE and not any(
			entry.in_fixed_wage for entry in policy.items if entry.rule in (m.MARRIAGE, m.CHILD)
		)
		ignored = {"order": "", "site": "", "workshop": "", "allowances_exempt": False}
		if family:
			ignored.update({"married": False, "children": 0})
		return len({replace(part.terms, **ignored) for part in parts}) == 1

	def add(self, row, part, days):
		hourly = part.terms.contract == m.HOURLY
		self.work[part.first].append(
			m.Work(
				site=row.site,
				workshop=frappe.get_cached_value("Payroll Site", row.site, "workshop"),
				days=days or 0,
				unpaid_days=(row.unpaid_leave or 0) + (row.absence or 0),
				sso_paid_days=row.sso_paid_days or 0,
				mission_days=row.mission_days or 0,
				shift_days={SHIFTS[row.shift]: row.shift_days} if row.shift_days else {},
				worked_minutes=minutes(row.worked),
				insured_days=(row.insured_days or 0) if hourly else None,
				**{f"{field}_minutes": minutes(row.get(field)) for field in HOURS},
			)
		)


def warning(row, hard_job):
	"""What is possible but needs a look."""
	overtime = minutes(row.overtime)
	if overtime and hard_job:
		return _("Overtime is not allowed in a hard and harmful job.")
	worked = (row.days or 0) - sum(
		row.get(field) or 0 for field in ("paid_leave", "unpaid_leave", "absence", "sso_paid_days")
	)
	if overtime > worked * MOST_OVERTIME:
		return _("More than 4 hours of overtime a day.")
	return None
