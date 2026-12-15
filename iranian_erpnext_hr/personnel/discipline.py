"""Disciplinary records, and what a dismissal under Article 27 of the Labour Code is checked against.

Article 27 lets the employer end the contract of a worker who neglects their duties, or who breaks the workshop's
disciplinary regulations after written warnings, with the positive opinion of the Islamic Labour Council (or, without
one, the guild association), and otherwise the decision of the dispute board. How many written warnings the
regulations require is the company's own approved regulations' answer, not the law's, so it is a setting. Whether
the warnings are needed for neglect as well as for a broken rule is read differently, so the check never refuses on
its own: the company chooses Off, Warn or Refuse (design 15.6, 7a).
"""

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.localization.calendar import format_jalali

SETTINGS = "Payroll Company Settings"
RECORD = "Disciplinary Record"
WRITTEN = ("Written Warning", "Written Warning Filed")
ART_27 = "Dismissal (Art. 27)"
OFF, WARN, REFUSE = "Off", "Warn", "Refuse"


def validate_record(doc):
	doc.company = frappe.db.get_value("Employee", doc.employee, "company")
	if getdate(doc.incident_date) > getdate(doc.issued_on):
		frappe.throw(_("The incident is after the day the record was issued."))
	if doc.notified_on and getdate(doc.notified_on) < getdate(doc.issued_on):
		frappe.throw(_("The record was given to the employee before it was issued."))


def check_notified(doc):
	if doc.action in WRITTEN and not doc.notified_on:
		frappe.throw(
			_(
				"Enter the day the warning was given to the employee. A warning the employee never got counts for nothing."
			)
		)


def written_warnings(employee, until):
	"""Submitted written warnings given to the person up to a day."""
	return frappe.get_all(
		RECORD,
		{"employee": employee, "docstatus": 1, "action": ("in", WRITTEN), "notified_on": ("<=", until)},
		["name", "notified_on"],
		order_by="notified_on",
	)


def check_dismissal(order):
	"""An End order for a dismissal under Article 27: the warnings and the opinion, as the company's setting says."""
	if order.end_reason != ART_27:
		return
	control, needed = frappe.db.get_value(
		SETTINGS, order.company, ["dismissal_control", "warnings_before_dismissal"]
	) or (OFF, 0)
	if (control or OFF) == OFF:
		return
	problems = []
	given = written_warnings(order.employee, order.last_day)
	if len(given) < (needed or 0):
		problems.append(
			_(
				"{0} written warnings were given to the employee up to {1}; the company's disciplinary regulations need {2}."
			).format(len(given), format_jalali(order.last_day), needed)
		)
	if not (order.dismissal_opinion or "").strip():
		problems.append(
			_(
				"Enter the positive opinion of the Islamic Labour Council or the guild association, or the decision of the dispute board."
			)
		)
	if not problems:
		return
	title = _("Dismissal under Article 27")
	if control == REFUSE:
		frappe.throw("<br>".join(problems), title=title)
	frappe.msgprint("<br>".join(problems), title=title, indicator="orange")
