"""What hourly leave, mission orders and overtime requests share: an approver, and the lock of the months they touch."""

import frappe
from frappe import _

from iranian_erpnext_hr.payroll import locks


class WorkRequest:
	"""A submittable document of one person for some days. It names ``days_of_work()``."""

	def set_company(self):
		self.company = frappe.db.get_value("Employee", self.employee, "company")

	def before_submit(self):
		approver = self.approver or frappe.db.get_value("Employee", self.employee, "leave_approver")
		user = frappe.session.user
		if approver and user not in (approver, "Administrator") and "HR Manager" not in frappe.get_roles():
			frappe.throw(_("Only {0} or an HR Manager submits it.").format(approver), frappe.PermissionError)
		self.approver = approver
		self.month_changed()

	def before_cancel(self):
		self.month_changed()

	def month_changed(self):
		first, last = self.days_of_work()
		locks.work_changed(self, self.employee, self.company, first, last)

	def others(self, filters):
		"""The other documents of the person that are not cancelled, with these filters."""
		return frappe.get_all(
			self.doctype,
			{"employee": self.employee, "docstatus": ("<", 2), "name": ("!=", self.name or ""), **filters},
			pluck="name",
		)
