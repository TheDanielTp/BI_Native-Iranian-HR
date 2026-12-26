"""Checks of the Employee document: bank account, family, and the dated statuses."""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.localization.calendar import format_jalali, from_jalali, to_jalali
from rahparvaz.party_identity.checks import digits, national_code_ok

from iranian_erpnext_hr.personnel import iban, periods, terms

ADULT = 18


def validate(doc, method=None):
	check_iban(doc)
	for fieldname in ("ir_insurance_periods", "ir_tax_periods", "ir_hard_job_periods"):
		periods.check_no_overlap(doc.get(fieldname) or [], _(doc.meta.get_label(fieldname)))
	periods.check_whole_months(doc.get("ir_tax_periods") or [], _(doc.meta.get_label("ir_tax_periods")))
	check_reliefs(doc)
	check_cost_splits(doc)
	check_group_service(doc)
	for row in doc.get("ir_dependants") or []:
		check_dependant(doc, row)
	if not doc.is_new() and doc.has_value_changed("company"):
		refuse_company_change(doc)


def check_reliefs(doc):
	"""Design 15.4, P1: a relief begins and ends with a Jalali month, and one kind does not overlap itself."""
	rows, label = doc.get("ir_tax_reliefs") or [], _(doc.meta.get_label("ir_tax_reliefs"))
	periods.check_whole_months(rows, label)
	for kind in {row.relief_kind for row in rows}:
		periods.check_no_overlap([row for row in rows if row.relief_kind == kind], f"{label}: {kind}")


def check_cost_splits(doc):
	"""Design 15.4, P4: from and to a Jalali month, and the shares of every month add up to 100."""
	rows, label = doc.get("ir_cost_splits") or [], _(doc.meta.get_label("ir_cost_splits"))
	periods.check_whole_months(rows, label)
	for row in rows:
		periods.check_order(row, label)
		if not 0 < (row.share or 0) <= 100:
			frappe.throw(_("{0}: a share is more than 0 and at most 100.").format(label))
		if frappe.db.get_value("Cost Center", row.cost_center, "company") != doc.company:
			frappe.throw(
				_("{0}: {1} is not a cost center of {2}.").format(label, row.cost_center, doc.company)
			)
	for day in sorted(set(periods.change_days(rows))):
		shares = [row.share for row in rows if periods.covers(row, day)]
		if shares and round(sum(shares), 6) != 100:
			frappe.throw(
				_("{0}: the shares from {1} add up to {2}, not 100.").format(
					label, format_jalali(day), sum(shares)
				)
			)


def check_group_service(doc):
	"""Design 15.4, P5: the times in other companies of the group, not overlapping each other or a contract here."""
	rows, label = doc.get("ir_group_service") or [], _(doc.meta.get_label("ir_group_service"))
	periods.check_no_overlap(rows, label)
	contracts = terms.contracts_of(doc.name) if rows and not doc.is_new() else []
	for row in rows:
		if not 0 <= (row.unpaid_days or 0) <= (getdate(row.to_date) - getdate(row.from_date)).days + 1:
			frappe.throw(_("{0}: the days without pay are more than the days of the period.").format(label))
		for contract in contracts:
			if getdate(row.from_date) <= contract.until and getdate(contract.from_date) <= getdate(
				row.to_date
			):
				frappe.throw(
					_("{0}: the period from {1} overlaps the contract {2}.").format(
						label, format_jalali(row.from_date), contract.name
					)
				)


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
