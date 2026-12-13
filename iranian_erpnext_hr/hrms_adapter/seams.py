"""The HRMS methods this app replaces or relies on.

An HRMS update that renames one of them would not raise an error: HRMS would simply stop calling ours and calculate by its
own rules. So payroll is refused when a method is gone or takes other arguments.
"""

import inspect
from functools import lru_cache

import frappe
from frappe import _

SALARY_SLIP = {
	"calculate_net_pay": ["self", "skip_tax_breakup_computation"],
	"get_working_days_details": ["self", "lwp", "for_preview", "lwp_days_corrected"],
	"get_year_to_date_period": ["self"],
	"compute_month_to_date": ["self"],
	"set_net_pay": ["self"],
	"create_benefits_ledger_entry": ["self"],
}
PAYROLL_ENTRY = {
	"validate_payroll_payable_account": ["self"],
	"fill_employee_details": ["self"],
	"create_salary_slips": ["self"],
	"submit_salary_slips": ["self"],
	"make_bank_entry": ["self", "for_withheld_salaries"],
	"delete_linked_salary_slips": ["self"],
	"cancel": ["self"],
}


def changed(cls, expected):
	"""The expected methods that ``cls`` no longer has, or has with other arguments."""
	problems = []
	for name, arguments in expected.items():
		method = getattr(cls, name, None)
		if method is None or list(inspect.signature(inspect.unwrap(method)).parameters) != arguments:
			problems.append(f"{cls.__name__}.{name}")
	return problems


@lru_cache(maxsize=1)
def problems():
	from hrms.payroll.doctype.payroll_entry.payroll_entry import PayrollEntry
	from hrms.payroll.doctype.salary_slip.salary_slip import SalarySlip

	return (*changed(SalarySlip, SALARY_SLIP), *changed(PayrollEntry, PAYROLL_ENTRY))


def check():
	if found := problems():
		frappe.throw(
			_("Iranian payroll does not fit the installed version of Frappe HR. Changed methods: {0}").format(
				", ".join(found)
			),
			title=_("Payroll Stopped"),
		)
