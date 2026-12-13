import frappe
from frappe import _
from frappe.model.document import Document
from rahparvaz.party_identity.checks import digits

from iranian_erpnext_hr.personnel import names, periods


class InsuranceWorkshop(Document):
	"""A workshop (کارگاه) registered with the social security organization."""

	def autoname(self):
		self.name = names.company_name(self)

	def validate(self):
		self.workshop_code = digits(self.workshop_code) or self.workshop_code
		if other := frappe.db.get_value(
			self.doctype,
			{"company": self.company, "workshop_code": self.workshop_code, "name": ("!=", self.name)},
		):
			frappe.throw(_("{0} has the workshop code {1} already.").format(other, self.workshop_code))
		label = _("Reliefs of the Employer Share")
		periods.check_no_overlap(self.reliefs, label)
		periods.check_whole_months(self.reliefs, label)
		for row in self.reliefs:
			if not 0 < row.rate <= 100:
				frappe.throw(_("{0} cannot be {1}.").format(_(row.meta.get_label("rate")), row.rate))
