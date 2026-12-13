"""What the lists do to each other and to the month: accepted lists file the month, remittances mark them paid."""

import frappe
from frappe import _
from frappe.utils import get_link_to_form, now_datetime

from iranian_erpnext_hr.filing import ACCEPTED, CHECKED, FILED_STATES, INSURANCE_LIST, MAIN, PAID, TAX_LIST
from iranian_erpnext_hr.filing import common as c
from iranian_erpnext_hr.payroll import locks


def needed(payroll_month):
	"""The main lists the month needs: ({(workshop, contract row)}, {tax workshop ID})."""
	sites = c.Sites()
	insurance, tax = set(), set()
	for record in c.records(payroll_month):
		tax.add(sites.tax_workshop(record.site))
		for line in record.lines:
			if line.rule in c.INSURANCE_RULES and not line.belongs_to:
				insurance.add((line.workshop, sites.contract_row(line.site or record.site)))
	return insurance, tax


def main_lists(payroll_month):
	insurance = {
		(row.workshop, row.contract_row or None): row
		for row in frappe.get_all(
			INSURANCE_LIST,
			filters={"payroll_month": payroll_month, "docstatus": 1, "kind": MAIN},
			fields=["name", "workshop", "contract_row", "status"],
		)
	}
	tax = {
		row.tax_workshop_id or "": row
		for row in frappe.get_all(
			TAX_LIST,
			filters={"payroll_month": payroll_month, "docstatus": 1, "kind": MAIN},
			fields=["name", "tax_workshop_id", "status"],
		)
	}
	return insurance, tax


def missing(payroll_month):
	"""Texts of the main lists that are not accepted yet."""
	insurance, tax = needed(payroll_month)
	have_insurance, have_tax = main_lists(payroll_month)
	texts = []
	for workshop, row in sorted(insurance, key=str):
		found = have_insurance.get((workshop, row))
		if not found or found.status not in FILED_STATES:
			label = f"{workshop} / {row}" if row else workshop
			texts.append(_("The insurance list of {0} is not accepted.").format(label))
	for workshop_id in sorted(tax):
		found = have_tax.get(workshop_id)
		if not found or found.status not in FILED_STATES:
			texts.append(
				_("The tax list {0} is not accepted.").format(workshop_id or _("without a workshop ID"))
			)
	return texts


def file_month(payroll_month):
	"""A posted month whose main lists are all accepted is filed."""
	month = frappe.get_doc(locks.MONTH, payroll_month, for_update=True)
	if month.status != locks.POSTED or missing(payroll_month):
		return False
	month.status = locks.FILED
	month.append("steps", {"action": "Filed", "user": frappe.session.user, "done_at": now_datetime()})
	locks.save(month)
	return True


def check_main_unique(doc, filters):
	if doc.kind != MAIN:
		return
	if name := frappe.db.get_value(
		doc.doctype,
		{
			"payroll_month": doc.payroll_month,
			"docstatus": 1,
			"kind": MAIN,
			"name": ("!=", doc.name),
			**filters,
		},
	):
		frappe.throw(
			_("{0} is already the main list. Later additions go to a supplementary list.").format(
				get_link_to_form(doc.doctype, name)
			)
		)


def accept(doc, accepted_on, number):
	doc.check_permission("submit")
	if doc.docstatus != 1 or doc.status != CHECKED:
		frappe.throw(_("Only a submitted list that is not accepted yet can be accepted."))
	if not (number or "").strip():
		frappe.throw(_("Enter the tracking number."))
	doc.db_set(
		{
			"status": ACCEPTED,
			"accepted_on": accepted_on,
			"acceptance_number": number.strip(),
			"accepted_by": frappe.session.user,
		}
	)
	doc.add_comment("Info", _("Accepted: {0}").format(number.strip()))
	refresh_paid(doc.payroll_month)
	return file_month(doc.payroll_month)


def refuse_cancel(doc):
	if doc.status != CHECKED:
		frappe.throw(_("An accepted list stays. A correction goes to a supplementary list."))


def refuse_while_listed(payroll_month):
	"""The posting of a month with submitted lists stays: the lists were made from it."""
	for doctype in (INSURANCE_LIST, TAX_LIST):
		if name := frappe.db.get_value(doctype, {"payroll_month": payroll_month, "docstatus": 1}):
			frappe.throw(
				_("{0} was made from this posting. Cancel it first.").format(get_link_to_form(doctype, name))
			)


# ---- paid


def left_to_remit(company, payroll_month, payee_kind, workshop=None):
	remittance = frappe.new_doc("Payroll Remittance")
	remittance.update(
		{"company": company, "payroll_month": payroll_month, "payee_kind": payee_kind, "workshop": workshop}
	)
	remittance.collect()
	return remittance.total


def refresh_paid(payroll_month, *_args):
	"""Accepted lists of the month become paid when nothing is left to remit for them, and accepted again when a
	remittance is cancelled."""
	from iranian_erpnext_hr.iranian_erpnext_hr.doctype.payroll_remittance.payroll_remittance import SSO, TAX

	company = frappe.db.get_value(locks.MONTH, payroll_month, "company")
	left = {}
	for doctype, payee_kind in ((INSURANCE_LIST, SSO), (TAX_LIST, TAX)):
		fields = ["name", "status"] + (["workshop"] if doctype == INSURANCE_LIST else [])
		for row in frappe.get_all(
			doctype,
			filters={"payroll_month": payroll_month, "docstatus": 1, "status": ("in", FILED_STATES)},
			fields=fields,
		):
			key = (payee_kind, row.get("workshop"))
			if key not in left:
				left[key] = left_to_remit(company, payroll_month, payee_kind, row.get("workshop"))
			status = PAID if not left[key] else ACCEPTED
			if row.status != status:
				frappe.db.set_value(doctype, row.name, "status", status)
