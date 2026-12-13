import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, getdate

from iranian_erpnext_hr.attendance.requests import WorkRequest

SHORTEST = 50  # km; Labour Code Art. 46


class MissionOrder(WorkRequest, Document):
	"""حکم مأموریت (design 12). Its days are mission days in the work summary."""

	def validate(self):
		self.set_company()
		if getdate(self.to_date) < getdate(self.from_date):
			frappe.throw(_("The mission ends before it begins."))
		self.days = (getdate(self.to_date) - getdate(self.from_date)).days + 1
		if cint(self.distance) < SHORTEST and not self.overnight:
			frappe.throw(
				_(
					"A mission is a trip of at least {0} km, or one with a night away (Labour Code Art. 46)."
				).format(SHORTEST)
			)
		if other := self.others({"from_date": ("<=", self.to_date), "to_date": (">=", self.from_date)}):
			frappe.throw(_("{0} is a mission on the same days.").format(other[0]))

	def days_of_work(self):
		return self.from_date, self.to_date
