"""Leave and attendance (design 12): the clock of a day, the Jalali year of leave, a pilot month whose proposed work summary
equals the one worked out by hand, the locks of work that changes later, and the import from an attendance device."""

import unittest
from datetime import date, datetime, time, timedelta
from fractions import Fraction

import frappe
from frappe.utils import add_days, flt, getdate
from rahparvaz.localization.calendar import from_jalali

from iranian_erpnext_hr.attendance import day as d
from iranian_erpnext_hr.attendance import leave, propose
from iranian_erpnext_hr.iranian_erpnext_hr.report.proposed_and_entered_work import (
	proposed_and_entered_work as compared,
)
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.settlement import case
from iranian_erpnext_hr.tests import fixtures as fx

COMPANY, ABBR = "_Test Leave and Attendance", "_TLA"
MONTH = PayrollMonth(1470, 2)
YEARLY, UNPAID, SICK = "_Test Yearly Leave", "_Test Unpaid Leave", "_Test Sick Leave"
MORNING, EVENING = "_Test Morning Shift", "_Test Evening Shift"
HOLIDAYS = "_Test Attendance Holidays"
DEVICE_NUMBER = "_T101"
SOME_DAY = date(2091, 5, 1)


def at(day, clock):
	hours, minutes = (int(part) for part in clock.split(":"))
	return datetime.combine(getdate(day), time()) + timedelta(hours=hours, minutes=minutes)


class TestDay(unittest.TestCase):
	"""One day against its shift; nothing is read from the database."""

	def shift(self, start="08:00", end="16:00", **values):
		first, last = at(SOME_DAY, start), at(SOME_DAY, end)
		return d.Shift(first, last if last > first else last + timedelta(days=1), **values)

	def test_work_before_and_after_the_shift_is_overtime(self):
		found = d.clocked([(at(SOME_DAY, "07:30"), at(SOME_DAY, "18:00"))], self.shift())
		self.assertEqual(found, d.Clocked(worked=630, overtime=150, night=0, shortfall=0))

	def test_a_late_start_within_the_grace_period_is_forgiven(self):
		spans = [(at(SOME_DAY, "08:10"), at(SOME_DAY, "16:00"))]
		self.assertEqual(d.clocked(spans, self.shift(late_grace=15)).shortfall, 0)
		self.assertEqual(d.clocked(spans, self.shift(late_grace=5)).shortfall, 10)

	def test_hourly_leave_excuses_a_shortfall(self):
		spans = [
			(at(SOME_DAY, "08:00"), at(SOME_DAY, "12:00")),
			(at(SOME_DAY, "13:00"), at(SOME_DAY, "16:00")),
		]
		self.assertEqual(d.clocked(spans, self.shift()).shortfall, 60)
		self.assertEqual(d.clocked(spans, self.shift(), excused=60).shortfall, 0)

	def test_a_night_shift_passes_midnight(self):
		spans = [(at(SOME_DAY, "22:00"), at(SOME_DAY + timedelta(days=1), "07:00"))]
		found = d.clocked(spans, self.shift("22:00", "06:00"))
		self.assertEqual(found, d.Clocked(worked=540, overtime=60, night=480, shortfall=0))

	def test_on_a_rest_day_everything_is_work_of_that_day(self):
		found = d.clocked([(at(SOME_DAY, "09:00"), at(SOME_DAY, "13:00"))], self.shift(), rest_day=True)
		self.assertEqual(found, d.Clocked(worked=240))

	def test_check_ins_are_taken_in_pairs(self):
		pairs, unpaired = d.spans([at(SOME_DAY, "16:00"), at(SOME_DAY, "08:00"), at(SOME_DAY, "12:00")])
		self.assertEqual(pairs, [(at(SOME_DAY, "08:00"), at(SOME_DAY, "12:00"))])
		self.assertTrue(unpaired)

	def test_rotation(self):
		self.assertEqual(d.rotation({d.MORNING, d.EVENING}), "Morning and Evening")
		self.assertEqual(d.rotation({d.NIGHT, d.EVENING, None}), "Night with Morning or Evening")
		self.assertIsNone(d.rotation({d.MORNING}))


class AttendanceCase(fx.PayrollTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		fx.make_payroll_company(COMPANY, ABBR)
		for name, values in (
			(YEARLY, {}),
			(UNPAID, {"is_lwp": 1}),
			(SICK, {"ir_paid_by_sso": 1, "allow_negative": 1}),
		):
			if not frappe.db.exists("Leave Type", name):
				frappe.get_doc({"doctype": "Leave Type", "leave_type_name": name, **values}).insert()
		for name, start, end, period in (
			(MORNING, "08:00", "16:00", "Morning"),
			(EVENING, "16:00", "00:00", "Evening"),
		):
			if not frappe.db.exists("Shift Type", name):
				frappe.get_doc(
					{
						"doctype": "Shift Type",
						"name": name,
						"start_time": start,
						"end_time": end,
						"ir_period": period,
					}
				).insert()
		days = [MONTH.start + timedelta(days=index) for index in range(MONTH.days)]
		cls.fridays = [day for day in days if day.weekday() == 4]
		cls.holiday = next(day for day in days[9:] if day.weekday() != 4)
		cls.working = [day for day in days if day not in (*cls.fridays, cls.holiday)]
		if not frappe.db.exists("Holiday List", HOLIDAYS):
			frappe.get_doc(
				{
					"doctype": "Holiday List",
					"holiday_list_name": HOLIDAYS,
					"from_date": PayrollMonth(1470, 1).start,
					"to_date": PayrollMonth(1471, 12).end,
					"holidays": [
						*(
							{"holiday_date": day, "description": "Friday", "weekly_off": 1}
							for day in cls.fridays
						),
						{"holiday_date": cls.holiday, "description": "Official holiday"},
					],
				}
			).insert()
		frappe.db.set_value(
			"Payroll Company Settings", COMPANY, {"yearly_leave_type": YEARLY, "overtime_needs_approval": 1}
		)
		cls.person = fx.make_employee(
			COMPANY,
			1,
			values={"default_shift": MORNING, "attendance_device_id": DEVICE_NUMBER},
		)
		# HRMS 16 reads the holiday list of a person from its assignments
		frappe.get_doc(
			{
				"doctype": "Holiday List Assignment",
				"applicable_for": "Employee",
				"assigned_to": cls.person,
				"holiday_list": HOLIDAYS,
				"from_date": PayrollMonth(1470, 1).start,
			}
		).insert().submit()

	def allocate(self, year):
		doc = frappe.get_doc({"doctype": "Yearly Leave Allocation", "company": COMPANY, "year": year})
		doc.append("rows", {})  # a new form brings an empty row; listing drops it
		doc.list_employees()
		doc.insert().submit()
		return doc

	def apply(self, leave_type, first, last=None, submit=True):
		doc = frappe.get_doc(
			{
				"doctype": "Leave Application",
				"employee": self.person,
				"leave_type": leave_type,
				"from_date": first,
				"to_date": last or first,
				"status": "Approved",
				"leave_approver": "Administrator",
				"company": COMPANY,
			}
		).insert()
		return doc.submit() if submit else doc

	def request(self, doctype, **values):
		return frappe.get_doc({"doctype": doctype, "employee": self.person, **values}).insert().submit()

	def clock_in(self, first, last):
		for moment in (first, last):
			frappe.get_doc({"doctype": "Employee Checkin", "employee": self.person, "time": moment}).insert()


class TestYearOfLeave(AttendanceCase):
	def test_entitlement_by_the_days_employed_and_the_hard_job(self):
		second = fx.make_employee(
			COMPANY,
			2,
			joined=PayrollMonth(1470, 7).start,
			values={"ir_hard_job_periods": [{"from_date": PayrollMonth(1470, 10).start}]},
		)
		doc = self.allocate(1470)
		rows = {row.employee: row for row in doc.rows}
		year_days = (PayrollMonth(1470, 12).end - PayrollMonth(1470, 1).start).days + 1
		autumn = sum(PayrollMonth(1470, month).days for month in (7, 8, 9))
		winter = sum(PayrollMonth(1470, month).days for month in (10, 11, 12))
		expected = round(float(Fraction(autumn * 26 + winter * 30, year_days)), 2)
		self.assertEqual(
			(rows[second].from_date, flt(rows[second].entitled), flt(rows[second].carried)),
			(PayrollMonth(1470, 7).start, expected, 0),
		)
		self.assertEqual(flt(rows[self.person].entitled), 26)
		self.assertEqual(
			frappe.db.get_value("Leave Allocation", rows[second].leave_allocation, "new_leaves_allocated"),
			expected,
		)
		# nobody is allocated twice
		again = frappe.get_doc({"doctype": "Yearly Leave Allocation", "company": COMPANY, "year": 1470})
		again.list_employees()
		self.assertEqual(again.rows, [])

	def test_carried_at_most_nine_days_and_the_balance_earned_so_far(self):
		self.allocate(1470)
		self.apply(YEARLY, self.working[0], self.working[2])
		self.assertEqual(leave.balance(self.person, COMPANY, PayrollMonth(1470, 12).end), 23)
		doc = self.allocate(1471)
		row = doc.rows[0]
		self.assertEqual((flt(row.carried), flt(row.above_limit), flt(row.total)), (9, 14, 35))
		day = PayrollMonth(1471, 4).end
		year_end = PayrollMonth(1471, 12).end
		year_days = (year_end - PayrollMonth(1471, 1).start).days + 1
		earned = flt(35 - 26 * (year_end - day).days / year_days, 2)
		self.assertEqual(leave.balance(self.person, COMPANY, day), earned)
		self.assertEqual(case.leave_balance(self.person, COMPANY, day), earned)
		# only what is earned can be taken, if the settings say so
		frappe.db.set_value("Payroll Company Settings", COMPANY, "leave_up_to_earned", 1)
		first = PayrollMonth(1471, 2).start
		with self.assertRaises(frappe.ValidationError):
			self.apply(YEARLY, first, add_days(first, 25), submit=False)


class TestPilotMonth(AttendanceCase):
	def record_month(self):
		"""A month of one person, as the devices and the forms record it."""
		work = self.working
		special = {work[index] for index in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11)}
		for day in work:
			if day not in special:
				self.clock_in(at(day, "08:00"), at(day, "16:00"))
		self.clock_in(at(work[0], "07:30"), at(work[0], "18:00"))  # 2:30 overtime, 2:00 approved
		self.request("Overtime Request", work_date=work[0], hours="2:00", reason="Stocktaking")
		self.clock_in(at(work[1], "08:40"), at(work[1], "16:00"))  # comes late with hourly leave
		self.request("Hourly Leave", leave_date=work[1], from_time="08:00:00", to_time="08:40:00")
		# work[2]: nothing at all, absent
		self.apply(YEARLY, work[3], work[4])
		self.apply(UNPAID, work[5])
		self.apply(SICK, work[6])
		for day in (work[7], work[8]):
			self.request(
				"Mission Order", from_date=day, to_date=day, destination="Qom", distance=140, purpose="Audit"
			)
		frappe.get_doc(
			{
				"doctype": "Shift Assignment",
				"employee": self.person,
				"company": COMPANY,
				"shift_type": EVENING,
				"start_date": work[9],
				"end_date": work[9],
			}
		).insert().submit()
		self.clock_in(at(work[9], "16:00"), at(work[9] + timedelta(days=1), "00:00"))  # 2:00 at night
		self.clock_in(at(work[10], "08:20"), at(work[10], "15:50"))  # 0:30 short
		# work[11]: present by the attendance, without times, as HRMS stores it
		frappe.get_doc(
			{
				"doctype": "Attendance",
				"employee": self.person,
				"company": COMPANY,
				"attendance_date": work[11],
				"status": "Present",
				"docstatus": 1,
			}
		).db_insert()
		self.clock_in(at(self.fridays[0], "09:00"), at(self.fridays[0], "13:00"))
		self.clock_in(at(self.holiday, "10:00"), at(self.holiday, "12:00"))

	def summary(self):
		self.allocate(1470)
		self.record_month()
		month = fx.open_month(COMPANY, MONTH)
		fx.bring_balances(month)
		((_employee, site, _first, _last),) = propose.people_of(month.name)
		doc = frappe.new_doc("Monthly Work Summary", payroll_month=month.name, site=site)
		doc.propose()
		return month, doc.insert()

	def test_the_proposal_equals_the_hand_made_summary(self):
		_month, doc = self.summary()
		present = len(self.working) - 7  # absent 1, leave 2 + 1 + 1, mission 2
		by_hand = {
			"days": MONTH.days,
			"paid_leave": 2,
			"unpaid_leave": 1,
			"sso_paid_days": 1,
			"absence": 1,
			"mission_days": 2,
			"overtime": "2:00",
			"night": "2:00",
			"friday": "4:00",
			"holiday": "2:00",
			"shortfall": "0:30",
			"hourly_leave": "0:40",
			"shift": "Morning and Evening",
			"shift_days": present,
		}
		(row,) = doc.rows
		self.assertEqual({field: row.get(field) for field in by_hand}, by_hand)
		self.assertEqual(doc.source, "Attendance")
		self.assertIn("2:30 of overtime worked, 2:00 approved", row.note)
		doc.submit()
		_columns, differences, _message, _chart, cards = compared.execute(
			{"payroll_month": doc.payroll_month}
		)
		self.assertEqual(differences, [])
		self.assertEqual([card["value"] for card in cards], [1, 1, 0])

	def test_work_that_changes_later_and_hourly_leave_in_the_balance(self):
		month, doc = self.summary()
		doc.submit()
		fx.step(month, "approve_inputs")
		self.apply(UNPAID, self.working[12])
		self.assertEqual(frappe.db.get_value(doc.doctype, doc.name, "outdated"), 1)
		fx.step(month, "send_back", reason="Leave came late")
		fx.step(month, "approve_inputs", ["changed after the work summary"])
		doc.reload()
		doc.still_correct()
		fx.step(month, "approve_inputs")
		fx.step(month, "calculate")
		fx.approve(month)
		self.assertEqual(month.status, "Approved")
		hourly = frappe.get_all(
			"Leave Adjustment",
			{"employee": self.person, "docstatus": 1, "ir_hourly_leave": 1},
			pluck="leaves_to_adjust",
		)
		self.assertEqual(hourly, [flt(Fraction(40, 60) / Fraction(44, 6), 2)])
		# an approved month is sent back before its work changes
		with self.assertRaises(frappe.ValidationError):
			self.apply(UNPAID, self.working[13])
		fx.step(month, "send_back", reason="Again")
		self.assertFalse(
			frappe.db.exists(
				"Leave Adjustment", {"employee": self.person, "docstatus": 1, "ir_hourly_leave": 1}
			)
		)

	def test_requests_follow_the_law(self):
		with self.assertRaises(frappe.ValidationError):  # Art. 46
			self.request(
				"Mission Order",
				from_date=self.working[0],
				to_date=self.working[0],
				destination="Karaj",
				distance=40,
				purpose="Visit",
			)
		with self.assertRaises(frappe.ValidationError):  # Art. 59
			self.request("Overtime Request", work_date=self.working[0], hours="4:30", reason="Late order")


class TestDeviceImport(AttendanceCase):
	def file(self, *lines):
		content = "\n".join(("Number,Date,Time,Direction", *lines)) + "\n"
		return (
			frappe.get_doc(
				{"doctype": "File", "file_name": "device.csv", "content": content.encode(), "is_private": 1}
			)
			.insert()
			.file_url
		)

	def test_check_ins_from_a_device_file(self):
		lines = (f"{DEVICE_NUMBER},1470/02/05,08:00,In", f"{DEVICE_NUMBER},۱۴۷۰/۰۲/۰۵,16:02,خروج")
		doc = frappe.get_doc(
			{
				"doctype": "Attendance Device Import",
				"company": COMPANY,
				"device": "Gate",
				"file": self.file(*lines, "_T999,1470/02/05,08:00,"),
			}
		).insert()
		self.assertEqual(len(doc.problems), 1)
		self.assertIn("_T999", doc.problems[0].message)
		with self.assertRaises(frappe.ValidationError):
			doc.submit()
		doc.reload()
		doc.file = self.file(*lines)
		doc.save()
		doc.submit()
		self.assertEqual(doc.new_checkins, 2)
		day = from_jalali(1470, 2, 5)
		found = frappe.get_all(
			"Employee Checkin",
			{"employee": self.person, "ir_import": doc.name},
			["time", "log_type"],
			order_by="time",
		)
		self.assertEqual(
			[(row.time, row.log_type) for row in found], [(at(day, "08:00"), "IN"), (at(day, "16:02"), "OUT")]
		)
		again = frappe.get_doc(
			{"doctype": "Attendance Device Import", "company": COMPANY, "file": self.file(*lines)}
		).insert()
		self.assertEqual((again.already_there, again.new_checkins), (2, 0))
		with self.assertRaises(frappe.ValidationError):
			again.submit()
		doc.cancel()
		self.assertFalse(frappe.db.exists("Employee Checkin", {"ir_import": doc.name}))
