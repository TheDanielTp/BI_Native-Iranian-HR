import frappe
from frappe import _
from frappe.model.document import Document

from iranian_erpnext_hr.attendance import devices

CHECKIN = "Employee Checkin"


class AttendanceDeviceImport(Document):
	"""One file of an attendance device. Saving reads it and lists what is wrong; submitting adds the check-ins that are not
	there yet; cancelling removes them again."""

	def validate(self):
		self.set("problems", [])
		self.found = []
		if not self.file:
			return
		file = frappe.get_doc("File", {"file_url": self.file})
		rows, problems = devices.read(file.get_content(), file.file_name, self.first_row_is_header)
		people = dict(
			frappe.get_all(
				"Employee",
				{"company": self.company, "attendance_device_id": ("is", "set")},
				["attendance_device_id", "name"],
				as_list=True,
			)
		)
		unknown = {}
		for line, number, moment, log_type in rows:
			if number in people:
				self.found.append((people[number], moment, log_type))
			else:
				unknown.setdefault(number, line)
		for line, message in problems:
			self.append("problems", {"message": _("Line {0}: {1}").format(line, message)})
		for number, line in unknown.items():
			self.append(
				"problems",
				{
					"message": _("Line {0}: no employee of {1} has the device number {2}.").format(
						line, self.company, number
					)
				},
			)
		existing = self.existing()
		self.lines = len(rows) + len(problems)
		self.number_of_people = len({employee for employee, _moment, _type in self.found})
		self.already_there = sum(1 for entry in self.found if entry[:2] in existing)
		self.new_checkins = len(self.found) - self.already_there
		moments = [moment for _employee, moment, _type in self.found]
		self.first_time, self.last_time = (min(moments), max(moments)) if moments else (None, None)

	def existing(self):
		if not self.found:
			return set()
		moments = [moment for _employee, moment, _type in self.found]
		return {
			(row.employee, row.time)
			for row in frappe.get_all(
				CHECKIN,
				{
					"employee": ("in", list({employee for employee, _moment, _type in self.found})),
					"time": ("between", (min(moments), max(moments))),
				},
				["employee", "time"],
			)
		}

	def before_submit(self):
		if self.problems:
			frappe.throw(_("Correct the file first: it has {0} problems.").format(len(self.problems)))
		if not self.new_checkins:
			frappe.throw(_("The file has nothing new."))

	def on_submit(self):
		existing = self.existing()
		for employee, moment, log_type in self.found:
			if (employee, moment) in existing:
				continue
			existing.add((employee, moment))
			checkin = frappe.get_doc(
				{
					"doctype": CHECKIN,
					"employee": employee,
					"time": moment,
					"log_type": log_type,
					"device_id": self.device,
					"ir_import": self.name,
				}
			)
			checkin.flags.ignore_permissions = True
			checkin.insert()

	def before_cancel(self):
		used = frappe.get_all(
			CHECKIN, {"ir_import": self.name, "attendance": ("is", "set")}, pluck="attendance"
		)
		if used:
			frappe.throw(
				_("Attendance was marked from these check-ins: {0}. Cancel it first.").format(
					", ".join(sorted(set(used))[:5])
				)
			)

	def on_cancel(self):
		for name in frappe.get_all(CHECKIN, {"ir_import": self.name}, pluck="name"):
			frappe.delete_doc(CHECKIN, name, ignore_permissions=True)
