"""The accounting of a month's payroll: made by payroll as a draft, checked and submitted by accounting (design 9.1)."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_link_to_form, getdate, now_datetime

from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.posting import month as posting
from iranian_erpnext_hr.posting import vouchers as v


class PayrollPosting(Document):
	def validate(self):
		self.set_month()
		if self.payroll_month and getdate(self.posting_date) < getdate(
			frappe.db.get_value(locks.MONTH, self.payroll_month, "start_date")
		):
			frappe.throw(_("The posting date is before the month."))

	def set_month(self):
		if not self.payroll_month and self.payroll_entry:  # a draft made before postings knew their month
			company, start = frappe.db.get_value(
				"Payroll Entry", self.payroll_entry, ["company", "start_date"]
			)
			self.payroll_month = frappe.db.get_value(locks.MONTH, {"company": company, "start_date": start})

	@frappe.whitelist()
	def check(self):
		"""Build the vouchers and try them in a savepoint; nothing stays in the ledger."""
		self.check_permission("write")
		self.set_month()
		vouchers = self.build()
		if not self.problems:
			self.note(v.check(self, vouchers, self.posting_date, self.remark()))
		self.checked_on = now_datetime()
		self.save()
		return not self.problems

	def build(self):
		vouchers, problems = posting.build(self.company, self.payroll_month)
		self.set("rows", v.as_rows(vouchers))
		self.total_debit = sum(row.debit for row in self.rows)
		self.total_credit = sum(row.credit for row in self.rows)
		self.set("problems", [])
		self.note(problems)
		return vouchers

	def note(self, problems):
		for message in problems:
			self.append("problems", {"message": message})

	def remark(self):
		return _("Payroll of {0}").format(self.payroll_month)

	def before_submit(self):
		month = frappe.get_doc(locks.MONTH, self.payroll_month)
		if month.is_trial:
			frappe.throw(
				_("{0} is a trial beside another payroll system: it is not posted.").format(month.name)
			)
		if month.status != locks.APPROVED:
			frappe.throw(
				_("Only an approved month is posted: {0} is {1}.").format(month.name, _(month.status))
			)
		vouchers = self.build()
		if self.problems:
			frappe.throw(
				"<br>".join(row.message for row in self.problems), title=_("The Payroll Cannot Be Posted")
			)
		names = v.journal_entries(self, vouchers, self.posting_date, self.remark())
		self.set(
			"vouchers",
			[
				{"journal_entry": name, "number_of_rows": len(rows), "total": sum(row.debit for row in rows)}
				for name, rows in zip(names, vouchers, strict=True)
			],
		)

	def on_submit(self):
		self.move_month(locks.APPROVED, locks.POSTED, "Posted")

	def before_cancel(self):
		"""Wages paid or withholdings remitted for the month stand on this posting; an advance does not."""
		paid = frappe.db.sql(
			"""select payment.name from `tabPayroll Payment Row` row
			join `tabPayroll Payment` payment on payment.name = row.parent
			where payment.docstatus = 1 and payment.kind = 'Wages' and row.payroll_month = %s limit 1""",
			self.payroll_month,
		)
		later = [("Payroll Payment", paid[0][0])] if paid else []
		if name := frappe.db.get_value(
			"Payroll Remittance", {"payroll_month": self.payroll_month, "docstatus": 1}
		):
			later.append(("Payroll Remittance", name))
		for doctype, name in later:
			frappe.throw(
				_("{0} pays from this posting. Cancel it first.").format(get_link_to_form(doctype, name))
			)

	def on_cancel(self):
		v.cancel([row.journal_entry for row in self.vouchers])
		self.move_month(locks.POSTED, locks.APPROVED, "Posting cancelled")

	def move_month(self, before, after, action):
		month = frappe.get_doc(locks.MONTH, self.payroll_month, for_update=True)
		if month.status != before:
			frappe.throw(_("This is not possible: {0} is {1}.").format(month.name, _(month.status)))
		month.status = after
		month.append("steps", {"action": action, "user": frappe.session.user, "done_at": now_datetime()})
		locks.save(month)
