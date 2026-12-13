import frappe
from frappe import _
from frappe.model.document import Document

from iranian_erpnext_hr import access


class HeadcountApproval(Document):
	"""How many people the parent company allows. The latest submitted one counts."""

	def validate(self):
		if not 1300 <= self.year <= 1500:
			frappe.throw(_("{0} is not a Jalali year.").format(self.year))
		seen = set()
		for row in self.rows:
			if row.number < 0:
				frappe.throw(_("Row {0}: the number is negative.").format(row.idx))
			for field in ("department", "site"):
				doctype = row.meta.get_field(field).options
				if row.get(field) and frappe.db.get_value(doctype, row.get(field), "company") != self.company:
					frappe.throw(_("Row {0}: {1} is of another company.").format(row.idx, row.get(field)))
			key = (row.department, row.site, row.contract_kind, row.staff_category)
			if key in seen:
				frappe.throw(_("Row {0} repeats an earlier row.").format(row.idx))
			seen.add(key)

	def before_submit(self):
		self.only_approving_company()

	def before_cancel(self):
		self.only_approving_company()

	def only_approving_company(self):
		if not access.may_use_company(self.approving_company, self.doctype):
			frappe.throw(
				_("Only a user of {0} can approve or withdraw this headcount.").format(
					self.approving_company
				),
				frappe.PermissionError,
			)
