"""Where a Salary Slip gets its numbers. The extension always calls it through this module, which is where the tests put their own."""

import frappe
from frappe import _

from iranian_erpnext_hr.payroll import calculation, locks


def calculate(slip):
	"""The ``payroll.calculation.Calculation`` of a Salary Slip."""
	month = locks.month_on(slip.company, slip.start_date)
	if not month:
		frappe.throw(_("{0} has no Payroll Month for this salary slip.").format(slip.company))
	return calculation.of_month(slip.employee, month.name)
