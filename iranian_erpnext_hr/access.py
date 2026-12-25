"""Who sees which personnel and pay records, on top of the role permissions.

- An employee sees their own record and their own submitted contracts, orders and salary slips, and nothing of anyone else.
  HRMS relies on a user permission for that, so an employee without one would see everybody.
- A payroll role shows only the companies the user has a user permission for. Without one it shows nothing. The same holds
  for everybody who reads personnel orders, because they show pay.
- An employee writes their own change requests, hourly leave and missions, and sees them in any state; HR decides them.
- A headcount approval is seen by the company it is for and by the company that approves it.
"""

import frappe
from frappe.permissions import get_user_permissions, get_valid_perms

SELF_SERVICE_ROLES = {"Employee", "Employee Self Service"}
HEADCOUNT = "Headcount Approval"
PAY = ("Salary Slip", "Personnel Order", "Payroll Deduction Plan")  # staff also need a company


def employee_query(user=None, doctype=None):
	user = user or frappe.session.user
	if user == "Administrator" or _is_staff("Employee", user):
		return ""
	return f"`tabEmployee`.user_id = {frappe.db.escape(user)}"


def employee_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	return user == "Administrator" or _is_staff("Employee", user) or doc.user_id == user


def own_query(user=None, doctype=None):
	"""For documents of one employee."""
	user = user or frappe.session.user
	if _sees_others(doctype, user):
		return ""
	return (
		f"(`tab{doctype}`.docstatus = 1 and `tab{doctype}`.employee in "
		f"(select name from `tabEmployee` where user_id = {frappe.db.escape(user)}))"
	)


def own_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	if _sees_others(doc.doctype, user):
		return True
	return doc.docstatus == 1 and frappe.db.get_value("Employee", doc.employee, "user_id") == user


def own_draft_query(user=None, doctype=None):
	"""For requests an employee writes: their own, in any state."""
	user = user or frappe.session.user
	if _sees_others(doctype, user):
		return ""
	return f"`tab{doctype}`.employee in (select name from `tabEmployee` where user_id = {frappe.db.escape(user)})"


def own_draft_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	if _sees_others(doc.doctype, user):
		return True
	return bool(doc.employee) and frappe.db.get_value("Employee", doc.employee, "user_id") == user


def payroll_query(user=None, doctype=None):
	user = user or frappe.session.user
	return "" if user == "Administrator" or companies(user, doctype) else "1 = 0"


def payroll_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	return user == "Administrator" or bool(companies(user, doc.doctype))


def month_query(user=None, doctype=None):
	"""HR picks the month of a work summary, but may not open it: it shows what the company pays."""
	user = user or frappe.session.user
	return payroll_query(user, doctype) if _reads(doctype, user) else ""


def month_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	return payroll_permission(doc, ptype, user) if _reads(doc.doctype, user) else True


def headcount_query(user=None, doctype=None):
	user = user or frappe.session.user
	if user == "Administrator":
		return ""
	names = ", ".join(frappe.db.escape(name) for name in companies(user, HEADCOUNT)) or "''"
	table = "`tabHeadcount Approval`"
	return f"({table}.company in ({names}) or {table}.approving_company in ({names}))"


def headcount_permission(doc, ptype=None, user=None, debug=False):
	return any(
		not company or may_use_company(company, HEADCOUNT, user)
		for company in (doc.company, doc.approving_company)
	)


def may_use_company(company, doctype, user=None):
	"""Whether the user has a user permission for this company that counts for the document type."""
	user = user or frappe.session.user
	return user == "Administrator" or company in companies(user, doctype)


def companies(user, doctype):
	"""A user permission that is only for another document type does not limit this one, so it does not open it either."""
	return {
		row.get("doc")
		for row in get_user_permissions(user).get("Company", [])
		if row.get("applicable_for") in (None, "", doctype)
	}


def _sees_others(doctype, user):
	if user == "Administrator":
		return True
	return _is_staff(doctype, user) and (doctype not in PAY or bool(companies(user, doctype)))


def _reads(doctype, user):
	return any(perm.read and not perm.permlevel for perm in get_valid_perms(doctype, user))


def _is_staff(doctype, user):
	"""Whether a role other than the self-service ones gives the user this doctype."""
	return any(
		perm.role not in SELF_SERVICE_ROLES and not perm.permlevel and (perm.read or perm.get("select"))
		for perm in get_valid_perms(doctype, user)
	)
