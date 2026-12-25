from frappe.model.document import Document

from iranian_erpnext_hr.personnel import change_request


class EmployeeChangeRequest(Document):
	"""Submitting decides the request: approved, it changes the employee file; rejected, it changes nothing."""

	def validate(self):
		change_request.validate(self)

	def before_submit(self):
		change_request.before_submit(self)

	def on_submit(self):
		change_request.apply(self)

	def before_cancel(self):
		change_request.refuse_cancel(self)
