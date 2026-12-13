"""What this app checks on HRMS leave and attendance documents."""

import frappe
from frappe import _
from frappe.utils import cint, flt

from iranian_erpnext_hr.attendance import leave
from iranian_erpnext_hr.hrms_adapter.switch import is_enabled
from iranian_erpnext_hr.payroll import locks


def leave_changed(doc, method=None):
	"""Leave Application, before it is submitted or cancelled."""
	if doc.status == "Approved":
		locks.work_changed(doc, doc.employee, doc.company, doc.from_date, doc.to_date)


def attendance_changed(doc, method=None):
	"""Attendance, before it is submitted or cancelled."""
	locks.work_changed(doc, doc.employee, doc.company, doc.attendance_date, doc.attendance_date)


def check_earned(doc, method=None):
	"""Leave Application: yearly leave only up to what is earned by its last day, if the settings say so."""
	if doc.status == "Rejected" or doc.docstatus or not is_enabled(doc.company):
		return
	if doc.leave_type != leave.yearly_type(doc.company):
		return
	if not cint(frappe.get_cached_value("Payroll Company Settings", doc.company, "leave_up_to_earned")):
		return
	earned = leave.balance(doc.employee, doc.company, doc.to_date)
	if flt(doc.total_leave_days) > earned:
		frappe.throw(
			_("By its last day only {0} days of yearly leave are earned, and {1} are asked for.").format(
				earned, flt(doc.total_leave_days)
			),
			title=_("Not Earned Yet"),
		)


def check_leave_type(doc, method=None):
	if doc.is_ppl and frappe.db.exists("Payroll Company Settings", {"enabled": 1}):
		frappe.throw(_("Iranian payroll pays leave in full or not at all: partly paid leave is not used."))
	if doc.get("ir_paid_by_sso") and doc.is_lwp:
		frappe.throw(_("Leave paid by the Social Security Organization is not also leave without pay."))
