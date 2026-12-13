"""What a group order proposes for each person. Pure arithmetic on the order in force and the legal numbers."""

from fractions import Fraction

import frappe
from frappe.utils import getdate
from rahparvaz.localization.calendar import from_jalali, to_jalali

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.rounding import UP, to_rial
from iranian_erpnext_hr.snapshot import versions


class LegalNumbers:
	"""The wage parameter set of a day, with what the calculation does not need itself."""

	def __init__(self, day):
		self.name = versions.parameter_set_on(versions.WAGE, day)
		doc = frappe.get_cached_doc(versions.PARAMETER_SET, self.name)
		self.minimum = versions.rial(doc.minimum_daily_wage)
		self.raise_rate, self.raise_per_day = doc.raise_rate, versions.rial(doc.raise_per_day)
		self.seniority_per_day = versions.rial(doc.seniority_per_day)
		self.tiers = {row.job_group: versions.rial(row.seniority_per_day) for row in doc.tiers}
		self.allowances = {
			m.HOUSING: versions.rial(doc.housing),
			m.GOODS: versions.rial(doc.goods),
			m.MARRIAGE: versions.rial(doc.marriage),
			m.CHILD: (doc.child_days or 0) * self.minimum,
		}

	def seniority(self, job_group):
		return self.tiers.get(job_group, self.seniority_per_day)


def raised_wage(old, rate, per_day, minimum, share=Fraction(1), hours_in_day=None):
	"""Old wage × (1 + rate) + amount, and at least the minimum. ``hours_in_day`` makes it the wage of an hour."""
	part = 1 / Fraction(hours_in_day) if hours_in_day else Fraction(share)
	return max(to_rial(old * (1 + rate) + per_day * part), to_rial(minimum * part, UP))


def raised(old, rate):
	return to_rial(Fraction(int(old or 0)) * (1 + rate))


def anniversaries(joined, first, last):
	"""The days in a period on which whole Jalali years of service are complete."""
	joined, start = getdate(joined), to_jalali(joined)
	# a year of service that begins on 30 Esfand is complete on the first day of the year after
	for year in range(max(to_jalali(first).year - 1, start.year + 1), to_jalali(last).year + 1):
		try:
			day = from_jalali(year, start.month, start.day)
		except ValueError:  # 30 Esfand of a leap year
			day = from_jalali(year + 1, 1, 1)
		if getdate(first) <= day <= getdate(last):
			yield day
