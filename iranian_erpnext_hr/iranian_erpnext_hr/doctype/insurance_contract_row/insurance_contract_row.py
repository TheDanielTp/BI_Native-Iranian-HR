import frappe
from frappe import _
from frappe.model.document import Document
from rahparvaz.party_identity.checks import digits

from iranian_erpnext_hr.personnel import names, periods


class InsuranceContractRow(Document):
	"""A contract of a workshop that has its own insurance list (ردیف پیمان)."""

	def autoname(self):
		self.row_number = digits(self.row_number) or self.row_number
		self.name = f"{self.row_number} - {self.workshop}"

	def validate(self):
		self.company = frappe.db.get_value("Insurance Workshop", self.workshop, "company")
		names.check_company(self, "project")
		periods.check_order(self, _("Contract"))
		if self.clearance_status == "Issued" and not (self.clearance_number and self.clearance_date):
			frappe.throw(_("An issued clearance needs its number and date."))
