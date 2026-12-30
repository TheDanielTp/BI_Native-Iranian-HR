"""The calculated pay of some months, added up by what the reader chooses (design 15.4, P11): two groups down, one across.

Slips and settlements are counted, drafts too, because the report is for the review before the approval. A recalculation is
not: what it changes is paid by a slip as a difference, with the month it belongs to."""

from fractions import Fraction

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.localization.calendar import MONTH_NAMES

from iranian_erpnext_hr.engine import rounding
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.posting.accounts import Accounts
from iranian_erpnext_hr.posting.month import Splits
from iranian_erpnext_hr.records import ACTIVE, DRAFT, LINE, RECORD, reading
from iranian_erpnext_hr.records.history import MONTH

MONEY = {"Amount": "amount", "Insurable": "insurable", "Taxable": "taxable"}
COSTS = ("Earning", "Employer")
SIDES = {"Earnings": ("Earning",), "Deductions": ("Deduction",), "Employer": ("Employer",), "Cost": COSTS}
MAX_COLUMNS = 60
LINKS = {
	"Employee": "Employee",
	"Work Site": "Payroll Site",
	"Cost Center": "Cost Center",
	"Project": "Project",
	"Pay Item": "Salary Component",
}
DIMENSIONS = (*LINKS, "Kind", "Paid in Month", "Belongs to Month")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	groups = [value for value in (filters.group_by, filters.then_by) if value]
	across = filters.across
	check(filters, groups, across)
	months = months_of(filters)
	totals, names, keys_across = {}, {}, {}
	for line in lines_of(filters, months, names):
		key = tuple(line[group] for group in groups)
		column = line[across] if across else None
		keys_across[column] = True
		row = totals.setdefault(key, {})
		row[column] = row.get(column, 0) + line["value"]
	order = sorted(keys_across, key=lambda value: str(value or ""))
	if len(order) > MAX_COLUMNS:
		frappe.throw(_("{0} columns are too many. Choose something else across.").format(len(order)))
	fields = {value: f"value_{number}" for number, value in enumerate(order)}
	rows = []
	for key in sorted(totals, key=lambda values: [str(value or "") for value in values]):
		row = {f"group_{number}": shown(groups[number], value) for number, value in enumerate(key)}
		if "Employee" in groups:
			row["employee_name"] = names.get(key[groups.index("Employee")])
		row.update({fields[column]: value for column, value in totals[key].items()})
		rows.append({**row, "total": sum(totals[key].values()), "currency": "IRR"})
	return columns(groups, across, fields), rows


def check(filters, groups, across):
	if not filters.company or not filters.from_month or not groups:
		frappe.throw(_("Choose the company, the first month and what to group by."))
	chosen = [*groups, *([across] if across else [])]
	if any(value not in DIMENSIONS for value in chosen) or (filters.value or "Amount") not in MONEY:
		frappe.throw(_("The report cannot be grouped by this."))
	if len(set(chosen)) != len(chosen):
		frappe.throw(_("The same thing is chosen twice."))
	if not filters.side and "Kind" not in chosen and "Pay Item" not in chosen:
		frappe.throw(
			_("Choose earnings, deductions or cost, or group by Kind: added together they mean nothing.")
		)


def months_of(filters):
	"""The months between the two, if the user may see them."""
	ends = [frappe.get_doc(MONTH, name) for name in (filters.from_month, filters.to_month) if name]
	for month in ends:
		month.check_permission("read")
		if month.company != filters.company:
			frappe.throw(_("{0} is not a month of {1}.").format(month.name, filters.company))
	first, last = ends[0], ends[-1]
	if getdate(last.start_date) < getdate(first.start_date):
		frappe.throw(_("The last month is before the first."))
	return frappe.get_list(
		MONTH,
		{"company": filters.company, "start_date": ("between", (first.start_date, last.start_date))},
		pluck="name",
		order_by="start_date",
		limit=0,
	)


def lines_of(filters, months, names):
	"""Each line with a value for every dimension; a line shared by a cost split comes in parts."""
	records = {
		record.name: record
		for record in frappe.get_list(
			RECORD,
			{
				"payroll_month": ("in", months or [""]),
				"status": ("in", (DRAFT, ACTIVE)),
				"recalculation": ("is", "not set"),
			},
			["name", "employee", "employee_name", "site", "payroll_month", "salary_slip", "settlement"],
			limit=0,
		)
	}
	resolver, splits = Accounts(filters.company), Splits()
	field = MONEY[filters.value or "Amount"]
	month_keys = {
		name: str(PayrollMonth.of(frappe.db.get_value(MONTH, name, "start_date"))) for name in months
	}
	conditions = {"parent": ("in", list(records) or [""]), "parenttype": RECORD, field: ("!=", 0)}
	conditions["side"] = ("in", SIDES[filters.side] if filters.side else ("Earning", "Deduction", "Employer"))
	if filters.salary_component:
		conditions["salary_component"] = filters.salary_component
	for line in frappe.get_all(
		LINE,
		conditions,
		["parent", "side", "salary_component", "site", "belongs_to", f"{field} as value"],
		order_by="parent, idx",
		limit=0,
	):
		record = records[line.parent]
		if record.settlement and filters.without_settlements:
			continue
		site = line.site or record.site
		if filters.site and site != filters.site:
			continue
		names[record.employee] = record.employee_name
		paid_in = month_keys[record.payroll_month]
		found = {
			"Employee": record.employee,
			"Work Site": site,
			"Pay Item": line.salary_component,
			"Kind": line.side,
			"Paid in Month": paid_in,
			"Belongs to Month": line.belongs_to or paid_in,
		}
		place = resolver.site(site)
		split = splits.of(record.employee, record.payroll_month) if line.side in COSTS else []
		if not split:
			yield {
				**found,
				"Cost Center": place.cost_center,
				"Project": place.project,
				"value": int(line.value),
			}
			continue
		# as the posting shares it (design 15.4, P4)
		weights = [Fraction(str(row.share)) for row in split]
		for row, part in zip(split, rounding.split(int(line.value), weights), strict=True):
			yield {
				**found,
				"Cost Center": row.cost_center,
				"Project": row.project or place.project,
				"value": part,
			}


def shown(dimension, value):
	if not value or dimension in LINKS:
		return value
	if dimension == "Kind":
		return _(value)
	year, month = value.split("-")
	return f"{_(MONTH_NAMES[int(month) - 1])} {year}"


def columns(groups, across, fields):
	found = []
	for number, group in enumerate(groups):
		column = {"fieldname": f"group_{number}", "label": _(group), "fieldtype": "Data", "width": 170}
		if group in LINKS:
			column.update({"fieldtype": "Link", "options": LINKS[group]})
		found.append(column)
		if group == "Employee":
			found.append(
				{"fieldname": "employee_name", "label": _("Employee Name"), "fieldtype": "Data", "width": 170}
			)
	if across:
		for value, field in fields.items():
			label = shown(across, value) or _("Without {0}").format(_(across))
			found.append(reading.money(field, _(label) if across == "Pay Item" else label, 150))
	return [*found, reading.money("total", _("Total"), 160)]
