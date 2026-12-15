from frappe.model.document import Document

from iranian_erpnext_hr.personnel import discipline


class DisciplinaryRecord(Document):
	"""A disciplinary action. It never changes pay: a deduction the regulations allow goes through an item batch."""

	def validate(self):
		discipline.validate_record(self)

	def before_submit(self):
		discipline.check_notified(self)
