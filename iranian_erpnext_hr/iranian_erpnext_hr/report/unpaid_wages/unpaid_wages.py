"""What each person is still owed, month by month, from payroll documents; compared with the ledger (design 9.2).

The ledger side is the balance of the wages payable accounts of the company's account sets. A difference means
something else was posted to them, or wages were paid outside payroll: it is shown, not explained away.
"""

import frappe
from frappe import _

from iranian_erpnext_hr.posting import owed
from iranian_erpnext_hr.records import reading


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company:
		frappe.throw(_("Choose a company."))
	frappe.has_permission("Company", "read", filters.company, throw=True)
	found = owed.owed(filters.company, filters.payroll_month, filters.employee)
	names = dict(
		frappe.get_all(
			"Employee",
			{"name": ("in", [employee for employee, _month in found] or [""])},
			["name", "employee_name"],
			as_list=True,
		)
	)
	rows = [
		{
			"employee": employee,
			"employee_name": names.get(employee),
			"payroll_month": month,
			"site": row.site,
			"net_pay": row.net,
			"paid": row.paid,
			"owed": row.owed,
			"currency": "IRR",
		}
		for (employee, month), row in sorted(found.items(), key=lambda pair: (pair[0][1], pair[0][0]))
		if row.owed or not filters.only_owed
	]
	return columns(), rows, None, None, summary(filters, found)


def summary(filters, found):
	total = sum(row.owed for row in found.values())
	result = [{"label": _("Owed"), "value": total, "datatype": "Currency", "currency": "IRR"}]
	if filters.payroll_month or filters.employee or not frappe.has_permission("GL Entry", "read"):
		return result  # the ledger is compared only with everything that is owed
	accounts = set(frappe.get_all("Payroll Account Set", {"company": filters.company}, pluck="wages_payable"))
	entries = frappe.get_all(
		"GL Entry",
		{"company": filters.company, "account": ("in", list(accounts) or [""]), "is_cancelled": 0},
		["debit", "credit"],
	)
	ledger = int(sum(entry.credit - entry.debit for entry in entries))
	result.append({"label": _("In the Ledger"), "value": ledger, "datatype": "Currency", "currency": "IRR"})
	result.append(
		{
			"label": _("Difference"),
			"value": ledger - total,
			"datatype": "Currency",
			"currency": "IRR",
			"indicator": "Green" if ledger == total else "Red",
		}
	)
	return result


def columns():
	return [
		{
			"fieldname": "employee",
			"label": _("Employee"),
			"fieldtype": "Link",
			"options": "Employee",
			"width": 140,
		},
		{"fieldname": "employee_name", "label": _("Employee Name"), "fieldtype": "Data", "width": 180},
		{
			"fieldname": "payroll_month",
			"label": _("Payroll Month"),
			"fieldtype": "Link",
			"options": "Payroll Month",
			"width": 140,
		},
		{
			"fieldname": "site",
			"label": _("Work Site"),
			"fieldtype": "Link",
			"options": "Payroll Site",
			"width": 150,
		},
		reading.money("net_pay", _("Net Pay")),
		reading.money("paid", _("Paid")),
		reading.money("owed", _("Owed")),
	]
