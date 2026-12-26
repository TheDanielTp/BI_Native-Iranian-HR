"""Cheques and promissory notes that employees give for their work (design 15.11). They belong to no balance: the company only
keeps them, so a voucher records them in the memorandum accounts, if the company named those."""

import frappe
from frappe import _
from frappe.utils import escape_html, getdate, today

GUARANTEE = "Employment Guarantee"
HELD, GIVEN_BACK, COLLECTED, CANCELLED = "Held", "Given Back", "Collected", "Cancelled"


def held(employee):
	return frappe.get_all(
		GUARANTEE,
		{"employee": employee, "docstatus": 1, "status": HELD},
		["name", "kind", "number", "amount"],
		order_by="received_on",
	)


def remind(doc):
	"""A termination ``on_submit``: what the company still holds of the person."""
	if found := held(doc.employee):
		frappe.msgprint(
			_("The company still holds: {0}").format(
				", ".join(escape_html(f"{_(row.kind)} {row.number or row.name}") for row in found)
			),
			title=_("Employment Guarantee"),
			indicator="orange",
		)


def vouchers(name):
	"""The vouchers of a guarantee that are not cancelled, oldest first."""
	return frappe.get_all(
		"Journal Entry",
		{"ir_payroll_doctype": GUARANTEE, "ir_payroll_document": name, "docstatus": ("<", 2)},
		pluck="name",
		order_by="creation",
	)


def make_voucher(doc):
	"""A draft for accounting to check and submit: received, or the opposite when it was given back or collected."""
	accounts = frappe.db.get_value(
		"Payroll Company Settings", doc.company, ["guarantee_account", "guarantee_contra_account"]
	)
	if not accounts or not all(accounts):
		frappe.throw(
			_("Payroll Company Settings of {0} does not name the memorandum accounts of guarantees.").format(
				doc.company
			)
		)
	if not doc.amount:
		frappe.throw(_("A guarantee without an amount has no voucher."))
	present, back = len(vouchers(doc.name)), doc.status != HELD
	if present > back:
		frappe.throw(_("{0} is recorded already.").format(doc.name))
	if back and not present:
		frappe.throw(_("{0} was never recorded, so there is nothing to reverse.").format(doc.name))
	debit, credit = reversed(accounts) if back else accounts
	remark = " - ".join(filter(None, (_(doc.kind), doc.number, doc.employee_name, _(doc.status))))
	entry = frappe.new_doc("Journal Entry")
	entry.update(
		{
			"company": doc.company,
			"posting_date": doc.released_on if back else doc.received_on or today(),
			"user_remark": remark,
			"ir_payroll_doctype": GUARANTEE,
			"ir_payroll_document": doc.name,
		}
	)
	entry.append(
		"memorandum_accounts", {"account": debit, "debit": doc.amount, "credit": 0, "remark": remark}
	)
	entry.append(
		"memorandum_accounts", {"account": credit, "debit": 0, "credit": doc.amount, "remark": remark}
	)
	return entry.insert()


def release(doc, status, day, note):
	if status not in (GIVEN_BACK, COLLECTED):
		frappe.throw(_("Choose whether it was given back or collected."))
	if doc.docstatus != 1 or doc.status != HELD:
		frappe.throw(_("The company does not hold this guarantee."))
	day = getdate(day)
	if not getdate(doc.received_on) <= day <= getdate():
		frappe.throw(_("The date is before the guarantee was received, or in the future."))
	if status == COLLECTED and not (note or "").strip():
		frappe.throw(_("Enter why it was collected."))
	doc.update({"status": status, "released_on": day, "release_note": (note or "").strip()})
	doc.save()


def take_back(doc):
	"""Undo a wrong release."""
	if doc.docstatus != 1 or doc.status not in (GIVEN_BACK, COLLECTED):
		frappe.throw(_("This guarantee was not given back or collected."))
	if len(vouchers(doc.name)) > 1:
		frappe.throw(_("Cancel or delete the voucher of the release first."))
	doc.update({"status": HELD, "released_on": None, "release_note": None})
	doc.save()
