import frappe
from frappe import _
from frappe.model.document import Document


class PayrollPosting(Document):
	def before_submit(self):
		# the voucher builder is slice 4 of the design; until then a posting is only a draft
		frappe.throw(_("Posting payroll to the ledger is not available yet."))
