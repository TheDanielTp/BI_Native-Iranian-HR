"""The Jalali month a payroll document belongs to."""

from datetime import timedelta
from typing import NamedTuple

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.localization.calendar import format_jalali, from_jalali, to_jalali


class PayrollMonth(NamedTuple):
	year: int
	month: int

	@classmethod
	def of(cls, date):
		"""The month that contains a (Gregorian) date."""
		jalali = to_jalali(date)
		return cls(jalali.year, jalali.month)

	@property
	def start(self):
		return from_jalali(self.year, self.month, 1)

	@property
	def end(self):
		return self.after(1).start - timedelta(days=1)

	def after(self, months):
		"""The month that many months later, or earlier."""
		index = self.year * 12 + self.month - 1 + months
		return PayrollMonth(index // 12, index % 12 + 1)

	def __str__(self):
		return f"{self.year}-{self.month:02}"

	@property
	def days(self):
		return (self.end - self.start).days + 1

	@property
	def tax_year(self):
		"""First and last day of the tax year, whatever the company's fiscal year is."""
		return from_jalali(self.year, 1, 1), PayrollMonth(self.year, 12).end


def months_later(date, months):
	"""The last day of a period of whole Jalali months that begins on ``date``."""
	day, month = to_jalali(date).day, PayrollMonth.of(date).after(months)
	return from_jalali(*month, min(day, month.days)) - timedelta(days=1)


def validate_whole_month(start_date, end_date):
	"""Refuse a period that is not exactly one Jalali month; returns the month."""
	month = PayrollMonth.of(start_date)
	if (getdate(start_date), getdate(end_date)) != (month.start, month.end):
		frappe.throw(
			_(
				"The payroll period must be one whole Jalali month, for example {0} to {1}. It is {2} to {3}."
			).format(
				format_jalali(month.start),
				format_jalali(month.end),
				format_jalali(start_date),
				format_jalali(end_date),
			),
			title=_("Payroll Period"),
		)
	return month
