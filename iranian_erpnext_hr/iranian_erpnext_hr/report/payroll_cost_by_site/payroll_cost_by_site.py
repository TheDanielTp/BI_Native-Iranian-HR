"""What a month's payroll cost each site: the pay items and what the employer pays on them, with the account they are
posted to. It is asked for by posting, which accounting may read (a month it may not, design 13.1); once the posting is
submitted its total is compared with the cost rows in the ledger."""

import frappe
from frappe import _

from iranian_erpnext_hr.posting import accounts as a
from iranian_erpnext_hr.posting import month as posting
from iranian_erpnext_hr.records import reading

COST_SIDES = ("Earning", "Employer")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.payroll_posting:
		frappe.throw(_("Choose a posting."))
	doc = frappe.get_doc("Payroll Posting", filters.payroll_posting)
	doc.check_permission("read")
	doc.set_month()
	month = frappe.get_doc("Payroll Month", doc.payroll_month)
	resolver = a.Accounts(month.company)
	totals = {}
	for record in posting.records(month.name):
		for line in record.lines:
			site = line.site or record.site
			if line.side not in COST_SIDES or not line.amount or (filters.site and site != filters.site):
				continue
			purpose = resolver.purpose(line, record.policy)
			target = purpose and resolver.find(site, a.DEBIT, purpose, line.salary_component)
			key = (site, line.side, line.salary_component, target.account if target else None)
			row = totals.setdefault(key, {"amount": 0, "people": set()})
			row["amount"] += int(line.amount)
			row["people"].add(record.employee)
	rows = []
	for (site, side, item, account), found in sorted(
		totals.items(), key=lambda pair: tuple(map(str, pair[0]))
	):
		place = resolver.site(site)
		rows.append(
			{
				"site": site,
				"cost_center": place.cost_center,
				"project": place.project,
				"side": _(side),
				"salary_component": item,
				"account": account,
				"people": len(found["people"]),
				"amount": found["amount"],
				"currency": "IRR",
			}
		)
	return columns(), rows, None, None, summary(doc, rows, filters)


def summary(doc, rows, filters):
	"""The month's cost and, for all sites together, the cost rows of the submitted posting."""
	cost = sum(row["amount"] for row in rows)
	found = [{"label": _("Payroll Cost"), "value": cost, "datatype": "Currency", "currency": "IRR"}]
	if filters.site or doc.docstatus != 1 or not frappe.has_permission("GL Entry", "read"):
		return found
	vouchers = [row.journal_entry for row in doc.vouchers]
	ledger = frappe.db.sql(
		"""select coalesce(sum(entry.debit - entry.credit), 0) from `tabGL Entry` entry
		join `tabAccount` account on account.name = entry.account
		where entry.voucher_no in %s and entry.is_cancelled = 0 and account.report_type = 'Profit and Loss'""",
		[tuple(vouchers) or ("",)],
	)[0][0]
	ledger = int(ledger)
	found.append(
		{"label": _("Cost in the Ledger"), "value": ledger, "datatype": "Currency", "currency": "IRR"}
	)
	found.append(
		{
			"label": _("Difference"),
			"value": ledger - cost,
			"datatype": "Currency",
			"currency": "IRR",
			"indicator": "Green" if ledger == cost else "Red",
		}
	)
	return found


def columns():
	return [
		{
			"fieldname": "site",
			"label": _("Work Site"),
			"fieldtype": "Link",
			"options": "Payroll Site",
			"width": 160,
		},
		{
			"fieldname": "cost_center",
			"label": _("Cost Center"),
			"fieldtype": "Link",
			"options": "Cost Center",
			"width": 160,
		},
		{
			"fieldname": "project",
			"label": _("Project"),
			"fieldtype": "Link",
			"options": "Project",
			"width": 120,
		},
		{"fieldname": "side", "label": _("Kind"), "fieldtype": "Data", "width": 100},
		{
			"fieldname": "salary_component",
			"label": _("Pay Item"),
			"fieldtype": "Link",
			"options": "Salary Component",
			"width": 180,
		},
		{
			"fieldname": "account",
			"label": _("Account"),
			"fieldtype": "Link",
			"options": "Account",
			"width": 200,
		},
		{"fieldname": "people", "label": _("People"), "fieldtype": "Int", "width": 80},
		reading.money("amount", _("Amount"), 150),
	]
