"""Records, lists, postings and remittances of each month side by side (design 13.2).

The lists take the lines that belong to a month, whichever record added them, so the records side is read the same
way. Remittances are read by the month they pay. A difference is shown, never explained away: a supplementary list not
yet made, a list built before a change, or an amount remitted with a later month all show here.
"""

import frappe
from frappe import _

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.filing import INSURANCE_LIST, TAX_LIST
from iranian_erpnext_hr.filing.common import belongs_to
from iranian_erpnext_hr.records import ACTIVE, LINE, RECORD, reading

INSURANCE = (m.INSURANCE_EMPLOYEE, m.INSURANCE_EMPLOYER, m.INSURANCE_UNEMPLOYMENT)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company:
		frappe.throw(_("Choose a company."))
	frappe.has_permission("Company", "read", filters.company, throw=True)
	# a trial month beside another payroll system is neither posted nor filed (design 8.5)
	live_from = frappe.db.get_value("Payroll Company Settings", filters.company, "live_from")
	if not live_from:
		return (
			columns(),
			[],
			_("Payroll is not live for {0} yet: there is nothing to file.").format(filters.company),
		)
	month_filters = {"company": filters.company, "start_date": (">=", live_from)}
	if filters.from_date:
		month_filters["end_date"] = (">=", filters.from_date)
	if filters.to_date:
		month_filters["start_date"] = ("between", (live_from, filters.to_date))
	months = frappe.get_all("Payroll Month", month_filters, ["name", "status"], order_by="start_date asc")
	rows = [row(month) for month in months]
	return columns(), rows, None, None, summary(rows)


def row(month):
	records = in_records(month.name)
	lists = {
		kind: frappe.get_all(kind, {"payroll_month": month.name, "docstatus": 1}, ["status", total])
		for kind, total in ((INSURANCE_LIST, "total_contributions"), (TAX_LIST, "total_tax"))
	}
	remitted = dict(
		frappe.db.sql(
			"""select remittance.payee_kind, sum(row.amount) from `tabPayroll Remittance Row` row
			join `tabPayroll Remittance` remittance on remittance.name = row.parent
			where remittance.docstatus = 1 and row.payroll_month = %s group by remittance.payee_kind""",
			month.name,
		)
	)
	result = {
		"payroll_month": month.name,
		"status": _(month.status),
		"posted": int(
			bool(
				frappe.db.exists(
					"Payroll Posting",
					{"payroll_month": month.name, "docstatus": 1, "payroll_entry": ("is", "set")},
				)
			)
		),
		"insurance_records": records["insurance"],
		"insurance_lists": int(sum(row.total_contributions for row in lists[INSURANCE_LIST])),
		"insurance_remitted": int(remitted.get("Social Security") or 0),
		"tax_records": records["tax"],
		"tax_lists": int(sum(row.total_tax for row in lists[TAX_LIST])),
		"tax_remitted": int(remitted.get("Tax Office") or 0),
		"lists_accepted": "{0} / {1}".format(
			sum(row.status in ("Accepted", "Paid") for kind in lists.values() for row in kind),
			sum(len(kind) for kind in lists.values()),
		),
		"currency": "IRR",
	}
	result["insurance_difference"] = result["insurance_lists"] - result["insurance_records"]
	result["tax_difference"] = result["tax_lists"] - result["tax_records"]
	return result


def in_records(payroll_month):
	"""Insurance and tax of the approved lines that belong to the month."""
	record, line = frappe.qb.DocType(RECORD), frappe.qb.DocType(LINE)
	belongs = belongs_to(payroll_month)
	found = (
		frappe.qb.from_(line)
		.join(record)
		.on(record.name == line.parent)
		.select(line.rule, line.amount, line.belongs_to, record.payroll_month)
		.where((line.parenttype == RECORD) & (record.status == ACTIVE))
		.where(line.rule.isin([*INSURANCE, m.TAX]))
		.where(
			(line.belongs_to == belongs)
			| (line.belongs_to.isnull() & (record.payroll_month == payroll_month))
		)
	).run(as_dict=True)
	return {
		"insurance": int(sum(row.amount for row in found if row.rule in INSURANCE)),
		"tax": int(sum(row.amount for row in found if row.rule == m.TAX)),
	}


def summary(rows):
	differences = sum(1 for row in rows if row["insurance_difference"] or row["tax_difference"])
	return [
		{
			"label": _("Months with a Difference"),
			"value": differences,
			"datatype": "Int",
			"indicator": "Red" if differences else "Green",
		}
	]


def columns():
	return [
		{
			"fieldname": "payroll_month",
			"label": _("Payroll Month"),
			"fieldtype": "Link",
			"options": "Payroll Month",
			"width": 140,
		},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
		{"fieldname": "posted", "label": _("Posted"), "fieldtype": "Check", "width": 70},
		reading.money("insurance_records", _("Insurance in the Records")),
		reading.money("insurance_lists", _("Insurance in the Lists")),
		reading.money("insurance_difference", _("Insurance Difference")),
		reading.money("insurance_remitted", _("Insurance Remitted")),
		reading.money("tax_records", _("Tax in the Records")),
		reading.money("tax_lists", _("Tax in the Lists")),
		reading.money("tax_difference", _("Tax Difference")),
		reading.money("tax_remitted", _("Tax Remitted")),
		{"fieldname": "lists_accepted", "label": _("Lists Accepted"), "fieldtype": "Data", "width": 110},
	]
