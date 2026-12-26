"""Hours of training per person (design 15.11), from the Training Events and Results of HRMS."""

import frappe
from frappe.utils import flt, getdate

EVENT, RESULT = "Training Event", "Training Result"


def hours(first, last):
	"""``([(employee, last day of the event, hours)], [events whose hours nobody entered])`` of the events that ended in a
	period. The result's hours of a person come first, then those of the event for everybody who was present."""
	events = frappe.get_all(
		EVENT,
		{"docstatus": 1, "event_status": ("!=", "Cancelled"), "end_time": ("between", (first, last))},
		["name", "event_name", "event_status", "end_time", "ir_hours"],
		order_by="end_time",
	)
	names = [event.name for event in events] or [""]
	results = dict(
		frappe.get_all(
			RESULT,
			{"training_event": ("in", names), "docstatus": 1},
			["training_event", "name"],
			as_list=True,
		)
	)
	given = {
		(row.parent, row.employee): flt(row.hours)
		for row in frappe.get_all(
			"Training Result Employee",
			{"parent": ("in", list(results.values()) or [""]), "parenttype": RESULT},
			["parent", "employee", "hours"],
		)
	}
	people = {}
	for row in frappe.get_all(
		"Training Event Employee",
		{"parent": ("in", names), "parenttype": EVENT},
		["parent", "employee", "attendance"],
	):
		people.setdefault(row.parent, {})[row.employee] = row.attendance
	found, unknown = [], []
	for event in events:
		result = results.get(event.name)
		if not result and event.event_status != "Completed":
			continue
		attendance = people.get(event.name, {})
		listed = {employee: value for (parent, employee), value in given.items() if parent == result}
		missing = False
		for employee in {*attendance, *listed} - {None, ""}:
			own = listed.get(employee)
			if not own and attendance.get(employee) != "Present":
				continue
			spent = own or flt(event.ir_hours)
			if spent:
				found.append((employee, getdate(event.end_time), spent))
			else:
				missing = True
		if missing:
			unknown.append(event.event_name)
	return found, unknown
