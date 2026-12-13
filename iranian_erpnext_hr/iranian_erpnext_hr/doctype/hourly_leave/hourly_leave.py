from datetime import timedelta

import frappe
from frappe import _
from frappe.model.document import Document

from iranian_erpnext_hr.attendance.propose import to_delta
from iranian_erpnext_hr.attendance.requests import WorkRequest
from iranian_erpnext_hr.inputs.times import clock


class HourlyLeave(WorkRequest, Document):
	"""Part of a working day away, paid from the yearly leave (design 12)."""

	def validate(self):
		self.set_company()
		start, end = to_delta(self.from_time), to_delta(self.to_time)
		if end <= start:
			frappe.throw(_("The leave ends before it begins."))
		self.minutes = int((end - start) / timedelta(minutes=1))
		self.duration = clock(self.minutes)
		for name in self.others({"leave_date": self.leave_date}):
			other = frappe.db.get_value(self.doctype, name, ["from_time", "to_time"], as_dict=True)
			if to_delta(other.from_time) < end and start < to_delta(other.to_time):
				frappe.throw(_("{0} is hourly leave at the same time.").format(name))

	def days_of_work(self):
		return self.leave_date, self.leave_date
