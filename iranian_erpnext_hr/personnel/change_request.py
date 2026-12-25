"""Changes an employee asks for in their own file: address, telephone, Sheba and family (design 12, 15.6 part 7b).

The employee writes the request; HR approves it, and only then is the employee file changed. A new Sheba is a bank field
(13.1), so it is approved only by whoever may change the bank fields, the Payroll Manager. Nobody approves their own
request. An approved request is not cancelled: a new request changes the file again, and the Employee keeps its history.
"""

import json

import frappe
from frappe import _
from frappe.utils import getdate, today
from rahparvaz.localization.calendar import format_jalali
from rahparvaz.party_identity.checks import digits, national_code_ok, postal_code_ok

from iranian_erpnext_hr.personnel import iban

REQUESTED, APPROVED, REJECTED = "Requested", "Approved", "Rejected"
ADD, END = "Add", "Set Last Day"
# request field -> Employee field
FIELDS = {
	"current_address": "current_address",
	"permanent_address": "permanent_address",
	"postal_code": "ir_postal_code",
	"cell_number": "cell_number",
	"iban": "iban",
}


def validate(doc):
	doc.company = frappe.db.get_value("Employee", doc.employee, "company")
	if doc.docstatus == 0:
		doc.status = REQUESTED
	normalise(doc)
	present = frappe.db.get_value("Employee", doc.employee, list(FIELDS.values()), as_dict=True)
	for field, target in FIELDS.items():
		value = doc.get(field)
		if value and str(value).strip() == str(present.get(target) or "").strip():
			frappe.throw(_("{0} is already {1}.").format(_(doc.meta.get_label(field)), value))
	if not any(doc.get(field) for field in FIELDS) and not doc.members:
		frappe.throw(_("The request changes nothing. Fill in what changes."))
	for row in doc.members:
		check_member(doc, row)


def normalise(doc):
	for field in ("current_address", "permanent_address"):
		doc.set(field, (doc.get(field) or "").strip() or None)
	if doc.iban:
		doc.iban = iban.normalise(doc.iban)
		if not iban.is_valid(doc.iban):
			frappe.throw(
				_("The Sheba {0} is not valid: IR and 24 digits with correct check digits.").format(doc.iban)
			)
	if doc.postal_code:
		doc.postal_code = digits(doc.postal_code)
		if not postal_code_ok(doc.postal_code):
			frappe.throw(_("The postal code {0} is not valid.").format(doc.postal_code))
	if doc.cell_number:
		doc.cell_number = digits(doc.cell_number)
		if len(doc.cell_number) != 11 or not doc.cell_number.startswith("09"):
			frappe.throw(
				_("The mobile number {0} is not valid: 11 digits beginning with 09.").format(doc.cell_number)
			)


def check_member(doc, row):
	label = _("Family row {0}").format(row.idx)
	if row.national_code:
		row.national_code = digits(row.national_code) or row.national_code
		if not national_code_ok(row.national_code):
			frappe.throw(_("{0}: the national code is not valid.").format(label))
	if row.action == ADD:
		row.to_date = row.end_reason = None
		if not (row.from_date or row.birth_date):
			frappe.throw(
				_("{0}: enter the date of birth or the day from which the person counts.").format(label)
			)
		return
	if not (row.to_date and row.end_reason):
		frappe.throw(_("{0}: enter the last day and why it ends.").format(label))
	present = matching_row(frappe.get_doc("Employee", doc.employee), row)
	if present.from_date and getdate(row.to_date) < getdate(present.from_date):
		frappe.throw(
			_("{0}: the last day is before {1}, the first.").format(label, format_jalali(present.from_date))
		)


def matching_row(employee, row):
	"""The family member of the file that an End row means: by national code, else by name."""
	found = [
		entry
		for entry in employee.get("ir_dependants") or []
		if entry.relation == row.relation
		and (
			(row.national_code and entry.national_code == row.national_code)
			or (
				not row.national_code and (entry.person_name or "").strip() == (row.person_name or "").strip()
			)
		)
	]
	if len(found) != 1:
		frappe.throw(
			_(
				"Family row {0}: the file has {1} members of that relation with this name or national code, not one."
			).format(row.idx, len(found))
		)
	return found[0]


def may_change_bank(user=None):
	"""Whether a role gives the user the protected bank fields of the Employee (13.1)."""
	roles = set(frappe.get_roles(user))
	return any(
		perm.role in roles and perm.write and perm.permlevel == 1
		for perm in frappe.get_meta("Employee").permissions
	)


def before_submit(doc):
	user = frappe.session.user
	doc.decided_by, doc.decided_on = user, today()
	if user != "Administrator" and frappe.db.get_value("Employee", doc.employee, "user_id") == user:
		frappe.throw(_("Nobody decides their own request."))
	if doc.flags.reject:
		if not (doc.decision_note or "").strip():
			frappe.throw(_("Say why the request is rejected."))
		doc.status = REJECTED
		return
	if doc.iban and not may_change_bank(user):
		frappe.throw(
			_(
				"A new Sheba is approved by whoever may change the bank fields of the employee file (the Payroll Manager)."
			)
		)
	doc.status = APPROVED


def apply(doc):
	"""Write the approved changes into the employee file, keeping what was there before."""
	if doc.status != APPROVED:
		return
	employee = frappe.get_doc("Employee", doc.employee)
	previous = {}
	for field, target in FIELDS.items():
		if doc.get(field):
			previous[target] = employee.get(target)
			employee.set(target, doc.get(field))
	for row in doc.members:
		if row.action == ADD:
			employee.append(
				"ir_dependants",
				{
					key: row.get(key)
					for key in (
						"relation",
						"person_name",
						"national_code",
						"birth_date",
						"from_date",
						"for_marriage",
						"for_child",
					)
				},
			)
			continue
		present = matching_row(employee, row)
		previous.setdefault("ir_dependants", []).append(
			{"person_name": present.person_name, "to_date": present.to_date, "end_reason": present.end_reason}
		)
		present.to_date, present.end_reason = row.to_date, row.end_reason
	employee.flags.ignore_permissions = True
	employee.save()
	doc.db_set("previous", json.dumps(previous, ensure_ascii=False, default=str, indent=1))


def refuse_cancel(doc):
	if doc.status == APPROVED:
		frappe.throw(_("An approved request is not cancelled. A new request changes the file again."))


@frappe.whitelist()
def reject(name: str, note: str) -> None:
	doc = frappe.get_doc("Employee Change Request", name)
	doc.check_permission("submit")
	doc.decision_note = note
	doc.flags.reject = True
	doc.submit()


@frappe.whitelist()
def own_employee() -> str | None:
	"""The employee of the signed-in user, to fill a new request."""
	return frappe.db.get_value("Employee", {"user_id": frappe.session.user}, "name")
