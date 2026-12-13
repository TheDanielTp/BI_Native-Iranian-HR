"""Which accounts payroll is posted to, for one site or for the whole company (design 4.5)."""

import frappe
from frappe import _
from frappe.model.document import Document

from iranian_erpnext_hr.posting.accounts import PARTY_TYPES


class PayrollAccountSet(Document):
	def validate(self):
		self.check_account(self.wages_payable, _("Wages Payable"))
		self.check_account(self.rounding_account, _("Net Pay Rounding"))
		seen = set()
		for row in self.rows:
			if bool(row.purpose) == bool(row.salary_component):
				frappe.throw(_("Row {0}: choose a purpose or a pay item.").format(row.idx))
			if not (row.expense_account or row.liability_account):
				frappe.throw(_("Row {0}: enter a debit account, a credit account or both.").format(row.idx))
			key = row.purpose or row.salary_component
			if key in seen:
				frappe.throw(_("Row {0}: {1} is in the set twice.").format(row.idx, _(key)))
			seen.add(key)
			self.check_account(row.expense_account, _("Row {0}").format(row.idx))
			self.check_account(row.liability_account, _("Row {0}").format(row.idx))
			if row.party:
				account_type = frappe.get_cached_value("Account", row.liability_account, "account_type") or ""
				if not row.liability_account or account_type not in PARTY_TYPES:
					frappe.throw(
						_("Row {0}: a party is only possible on a credit account that takes one.").format(
							row.idx
						)
					)

	def check_account(self, account, where):
		if not account:
			return
		found = frappe.get_cached_value("Account", account, ["company", "is_group"], as_dict=True)
		if not found or found.company != self.company:
			frappe.throw(_("{0}: {1} is not an account of {2}.").format(where, account, self.company))
		if found.is_group:
			frappe.throw(_("{0}: {1} is a group account.").format(where, account))
