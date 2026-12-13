from datetime import timedelta

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate
from rahparvaz.localization.calendar import format_jalali, from_jalali, to_jalali

from iranian_erpnext_hr.payroll.month import PayrollMonth

# holidays with the same Jalali date every year. The lunar ones are announced for each year.
FIXED = (
	(1, 1, "عید نوروز"),
	(1, 2, "عید نوروز"),
	(1, 3, "عید نوروز"),
	(1, 4, "عید نوروز"),
	(1, 12, "روز جمهوری اسلامی"),
	(1, 13, "روز طبیعت"),
	(2, 11, "روز جهانی کارگر"),
	(3, 14, "رحلت امام خمینی"),
	(3, 15, "قیام ۱۵ خرداد"),
	(11, 22, "پیروزی انقلاب اسلامی"),
	(12, 29, "ملی شدن صنعت نفت"),
)
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class OfficialHolidayCalendar(Document):
	"""The official holidays of a Jalali year. The Holiday Lists that ERPNext and HRMS use are made from it."""

	def validate(self):
		if not 1300 <= self.year <= 1500:
			frappe.throw(_("{0} is not a Jalali year.").format(self.year))
		self.holidays.sort(key=lambda row: (getdate(row.holiday_date), row.province or ""))
		seen = set()
		for index, row in enumerate(self.holidays, 1):
			row.idx = index
			if to_jalali(row.holiday_date).year != self.year:
				frappe.throw(
					_("{0} is not in the year {1}.").format(format_jalali(row.holiday_date), self.year)
				)
			key = (getdate(row.holiday_date), row.province or "")
			if key in seen:
				frappe.throw(_("{0} is listed twice.").format(format_jalali(row.holiday_date)))
			seen.add(key)
		for row in self.lists:
			if row.second_rest_day == row.rest_day:
				row.second_rest_day = None

	@property
	def period(self):
		return PayrollMonth(self.year, 1).start, PayrollMonth(self.year, 12).end

	@frappe.whitelist()
	def add_fixed_holidays(self) -> None:
		"""The holidays with a fixed Jalali date, as rows to check. The others are entered by hand."""
		self.check_permission("write")
		present = {getdate(row.holiday_date) for row in self.holidays if not row.province}
		for month, day, title in FIXED:
			date = from_jalali(self.year, month, day)
			if date not in present:
				self.append(
					"holidays", {"holiday_date": date, "title": title, "kind": "Fixed", "for_workers": 1}
				)

	def on_update(self):
		for row in self.lists:
			self.make_list(row)

	def make_list(self, row):
		first, last = self.period
		holidays = {}
		for offset in range((last - first).days + 1):
			date = first + timedelta(days=offset)
			if WEEKDAYS[date.weekday()] in (row.rest_day, row.second_rest_day):
				holidays[date] = {
					"holiday_date": date,
					"weekly_off": 1,
					"description": _(WEEKDAYS[date.weekday()]),
				}
		for entry in self.holidays:
			# a holiday on a rest day stays a rest day, so that the number of both is right
			date = getdate(entry.holiday_date)
			if entry.for_workers and entry.province in (None, "", row.province) and date not in holidays:
				holidays[date] = {"holiday_date": date, "weekly_off": 0, "description": entry.title}
		name = row.holiday_list or f"{row.title} {self.year}"
		exists = frappe.db.exists("Holiday List", name)
		if exists and not row.holiday_list:
			frappe.throw(_("There is a Holiday List {0} already. Choose another title.").format(name))
		doc = frappe.get_doc("Holiday List", name) if exists else frappe.new_doc("Holiday List")
		doc.update(
			{
				"holiday_list_name": name,
				"from_date": first,
				"to_date": last,
				"holidays": [holidays[date] for date in sorted(holidays)],
			}
		)
		doc.save(ignore_permissions=True)
		if not row.holiday_list:
			row.db_set("holiday_list", doc.name)
