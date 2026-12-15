"""The accounting of a month's payroll: made by payroll as a draft, checked and submitted by accounting (design 9.1)."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_link_to_form, getdate, now_datetime

from iranian_erpnext_hr.filing import state
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.posting import month as posting
from iranian_erpnext_hr.posting import vouchers as v
from iranian_erpnext_hr.settlement import provisions

SOURCES = ("payroll_entry", "employee_settlement", "payroll_provision")


class PayrollPosting(Document):
	"""Of a month (its Payroll Entry), of a settlement, or of a provision."""

	def onload(self):
		# rahparvaz refuses this date without a reason from the role that may change locked periods (design 15.4, I1)
		self.set_onload("locked", v.locked(self.company, self.posting_date))

	def validate(self):
		if len([field for field in SOURCES if self.get(field)]) != 1:
			frappe.throw(_("A posting is of a Payroll Entry, an Employee Settlement or a Payroll Provision."))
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
		warnings = []
		if not self.problems:
			self.note(v.check(self, vouchers, self.posting_date, self.remark(), warnings))
		ok = not self.problems
		self.note(warnings)  # shown with the problems, but they do not stop the posting (design 15.4, I3)
		self.checked_on = now_datetime()
		self.save()
		return ok

	@property
	def settlement(self):
		return (
			frappe.get_doc("Employee Settlement", self.employee_settlement)
			if self.employee_settlement
			else None
		)

	def build(self):
		if self.employee_settlement:
			found = posting.records(settlement=self.employee_settlement)
			vouchers, problems = posting.build(
				self.company, found=found, usage=provisions.amounts_of(provisions.usage(self.settlement))
			)
		elif self.payroll_provision:
			vouchers, problems = provisions.build_posting(
				frappe.get_doc("Payroll Provision", self.payroll_provision)
			)
		else:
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
		if self.employee_settlement:
			return _("Settlement of {0}: {1}").format(self.settlement.employee_name, self.employee_settlement)
		if self.payroll_provision:
			kind, day = frappe.db.get_value(
				"Payroll Provision", self.payroll_provision, ["kind", "provision_date"]
			)
			return _("Provision for {0} on {1}: {2}").format(_(kind), day, self.payroll_provision)
		return _("Payroll of {0}").format(self.payroll_month)

	def before_submit(self):
		source = self.employee_settlement and self.settlement
		if source and source.docstatus != 1:
			frappe.throw(_("{0} is not submitted.").format(self.employee_settlement))
		if (
			self.payroll_provision
			and frappe.db.get_value("Payroll Provision", self.payroll_provision, "docstatus") != 1
		):
			frappe.throw(_("{0} is not submitted.").format(self.payroll_provision))
		month = frappe.get_doc(locks.MONTH, self.payroll_month) if self.payroll_month else None
		if month and month.is_trial:
			frappe.throw(
				_("{0} is a trial beside another payroll system: it is not posted.").format(month.name)
			)
		if self.payroll_entry and month.status != locks.APPROVED:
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
		if self.employee_settlement:
			provisions.remember_usage(self.settlement, provisions.usage(self.settlement))
		elif self.payroll_entry:
			self.move_month(locks.APPROVED, locks.POSTED, "Posted")

	def before_cancel(self):
		"""Wages paid, withholdings remitted or lists filed for the month stand on this posting; an advance does not."""
		v.refuse_locked_cancel(self, [row.journal_entry for row in self.vouchers])
		if self.employee_settlement:
			return self.refuse_settlement_cancel()
		if self.payroll_provision:
			return self.refuse_provision_cancel()
		state.refuse_while_listed(self.payroll_month)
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

	def refuse_settlement_cancel(self):
		paid = frappe.db.sql(
			"""select payment.name from `tabPayroll Payment Row` row
			join `tabPayroll Payment` payment on payment.name = row.parent
			where payment.docstatus = 1 and row.employee_settlement = %s limit 1""",
			self.employee_settlement,
		)
		if paid:
			frappe.throw(
				_("{0} pays from this posting. Cancel it first.").format(
					get_link_to_form("Payroll Payment", paid[0][0])
				)
			)
		if name := frappe.db.get_value(
			"Payroll Remittance", {"payroll_month": self.payroll_month, "docstatus": 1}
		):
			frappe.throw(
				_("{0} pays from this posting. Cancel it first.").format(
					get_link_to_form("Payroll Remittance", name)
				)
			)

	def refuse_provision_cancel(self):
		kind, day, company = frappe.db.get_value(
			"Payroll Provision", self.payroll_provision, ["kind", "provision_date", "company"]
		)
		later = frappe.db.sql(
			"""select posting.name from `tabPayroll Posting` posting
			join `tabPayroll Provision` provision on provision.name = posting.payroll_provision
			where posting.docstatus = 1 and provision.kind = %s and provision.company = %s and provision.provision_date > %s limit 1""",
			(kind, company, day),
		)
		if later:
			frappe.throw(
				_("{0} continues from this posting. Cancel it first.").format(
					get_link_to_form("Payroll Posting", later[0][0])
				)
			)

	def on_cancel(self):
		v.cancel([row.journal_entry for row in self.vouchers], self)
		if self.employee_settlement:
			provisions.remember_usage(self.settlement, {})
		elif self.payroll_entry:
			self.move_month(locks.POSTED, locks.APPROVED, "Posting cancelled")

	def move_month(self, before, after, action):
		month = frappe.get_doc(locks.MONTH, self.payroll_month, for_update=True)
		if month.status != before:
			frappe.throw(_("This is not possible: {0} is {1}.").format(month.name, _(month.status)))
		month.status = after
		month.append("steps", {"action": action, "user": frappe.session.user, "done_at": now_datetime()})
		locks.save(month)
