"""Checks of the Employee document: bank account, family, and the dated statuses."""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.localization.calendar import format_jalali, from_jalali, to_jalali
from rahparvaz.party_identity.checks import digits, national_code_ok

from iranian_erpnext_hr.personnel import iban, periods

ADULT = 18


def validate(doc, method=None):
	check_iban(doc)
	for fieldname in ("ir_insurance_periods", "ir_tax_periods", "ir_hard_job_periods"):
		periods.check_no_overlap(doc.get(fieldname) or [], _(doc.meta.get_label(fieldname)))
	periods.check_whole_months(doc.get("ir_tax_periods") or [], _(doc.meta.get_label("ir_tax_periods")))
	for row in doc.get("ir_dependants") or []:
		check_dependant(doc, row)
	if not doc.is_new() and doc.has_value_changed("company"):
		refuse_company_change(doc)


def check_iban(doc):
	if not doc.iban:
		return
	doc.iban = iban.normalise(doc.iban)
	if doc.iban.startswith("IR") and not iban.is_valid(doc.iban):
		frappe.throw(
			_("The Sheba {0} is not valid: IR and 24 digits with correct check digits.").format(doc.iban)
		)


def check_dependant(doc, row):
	label = f"{_('Family Members')}: {row.person_name}"
	if row.national_code:
		row.national_code = digits(row.national_code) or row.national_code
		if not national_code_ok(row.national_code):
			frappe.throw(_("{0}: the national code is not valid.").format(label))
	if (row.for_marriage and row.relation != "Spouse") or (row.for_child and row.relation != "Child"):
		frappe.throw(
			_(
				"{0}: only a spouse counts for the marriage allowance, and only a child for the child allowance."
			).format(label)
		)
	if not row.from_date and (row.for_marriage or row.for_child):
		# a child counts from its birth, or from the first day of work
		if not (row.for_child and row.birth_date):
			frappe.throw(_("{0}: enter the first day on which the person counts.").format(label))
		row.from_date = max(getdate(row.birth_date), getdate(doc.date_of_joining))
	if row.birth_date and row.from_date and getdate(row.from_date) < getdate(row.birth_date):
		frappe.throw(_("{0}: the first day is before the birth.").format(label))
	if row.for_child and not row.to_date and row.end_reason != "Disability":
		if not row.birth_date:
			frappe.throw(_("{0}: enter the date of birth or the last day.").format(label))
		row.to_date, row.end_reason = day_before_adult(row.birth_date), "Age 18"
		frappe.msgprint(
			_(
				"{0} counts for the child allowance until {1}. Change the last day if the child studies after that; with a disability it can stay empty."
			).format(row.person_name, format_jalali(row.to_date)),
			alert=True,
		)
	periods.check_order(row, label)
	periods.check_order(row, label, "insured_from", "insured_to")


def day_before_adult(birth_date):
	born = to_jalali(birth_date)
	try:
		birthday = from_jalali(born.year + ADULT, born.month, born.day)
	except ValueError:  # born on 30 Esfand
		birthday = from_jalali(born.year + ADULT + 1, 1, 1)
	return birthday - timedelta(days=1)


def refuse_company_change(doc):
	if contract := frappe.db.get_value("Employment Contract", {"employee": doc.name, "docstatus": 1}):
		frappe.throw(
			_(
				"{0} has the contract {1} with {2}. End it, and enter the person as a new employee of the other company."
			).format(doc.employee_name, contract, doc.get_doc_before_save().company)
		)
