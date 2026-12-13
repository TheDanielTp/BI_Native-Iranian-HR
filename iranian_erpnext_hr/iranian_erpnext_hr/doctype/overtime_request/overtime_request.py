import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from iranian_erpnext_hr.attendance.requests import WorkRequest
from iranian_erpnext_hr.inputs.times import clock, minutes
from iranian_erpnext_hr.inputs.work import MOST_OVERTIME
from iranian_erpnext_hr.personnel import terms


class OvertimeRequest(WorkRequest, Document):
	"""Overtime approved before the work (design 12)."""

	def validate(self):
		self.set_company()
		try:
			self.minutes = minutes(self.hours)
		except ValueError as error:
			frappe.throw(str(error))
		if not self.minutes:
			frappe.throw(_("Enter the hours."))
		if self.minutes > MOST_OVERTIME:
			frappe.throw(_("Overtime is at most 4 hours a day (Labour Code Art. 59)."))
		self.hours = clock(self.minutes)
		if terms.hard_job_on(frappe.get_doc("Employee", self.employee), getdate(self.work_date)):
			frappe.throw(_("Overtime is not allowed in a hard and harmful job."))
		if other := self.others({"work_date": self.work_date}):
			frappe.throw(_("{0} is the overtime of the same day. Amend it instead.").format(other[0]))

	def days_of_work(self):
		return self.work_date, self.work_date
