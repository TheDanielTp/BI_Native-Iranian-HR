from frappe.model.document import Document

from iranian_erpnext_hr.setup import permissions


class IranianHRSettings(Document):
	"""Choices that apply to the whole site, because a permission is the same for every company on it."""

	def on_update(self):
		permissions.protect_self_service()
