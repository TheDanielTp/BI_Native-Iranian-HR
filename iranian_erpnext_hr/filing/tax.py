"""The salary tax list of a month and tax workshop (design 10.2).

People belong to the tax workshop of their home site's insurance workshop; people on sites without one are on the list
without a workshop ID. The main list has the month's own records; a correction list has what later records added to the
month's tax and that no submitted list of the month has yet. The official layout is not known (D7), so the columns are
the ones the policy items name.
"""

from frappe import _

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.filing import MAIN, TAX_LIST
from iranian_erpnext_hr.filing import common as c

COLUMNS = {
	"Continuous Cash Pay": "continuous_cash",
	"Continuous Non-Cash Benefits": "continuous_non_cash",
	"Overtime": "overtime",
	"Other Cash Pay": "other_cash",
	"Other Non-Cash Benefits": "other_non_cash",
	"Eid": "eid",
	"Leave Paid Out": "leave_pay",
	"Severance": "severance",
}
EXEMPT = {
	"Exempt": "exempt_items",
	"Exempt up to the Approved Amount": "exempt_allowances",
	"Eid Limit": "exempt_eid",
	"Non-Cash Limit": "exempt_non_cash",
	"Taxable": "exempt_items",
}
AMOUNTS = (
	"days",
	*COLUMNS.values(),
	"total_pay",
	*dict.fromkeys(EXEMPT.values()),
	"deducted",
	"taxable",
	"tax",
)
STATUS = {m.MAIN_EMPLOYER: "Main Employer", m.OTHER_EMPLOYER: "Other Employer", m.EXEMPT_PERSON: "Exempt"}


def build(doc):
	"""``(rows, problems)`` of a list, from the records."""
	return Builder(doc).run()


class Builder:
	def __init__(self, doc):
		self.doc = doc
		self.sites, self.items, self.people = c.Sites(), c.Items(), c.People()
		self.start, self.end = c.month_dates(doc.payroll_month)
		self.belongs = c.belongs_to(doc.payroll_month)
		self.month = c.jalali(doc.payroll_month)
		self.problems, self.people_rows = [], {}

	def run(self):
		if self.doc.kind == MAIN:
			for record in c.records(self.doc.payroll_month):
				if self.here(record):
					self.add_month(record)
		else:
			done = c.listed(
				TAX_LIST,
				self.doc.payroll_month,
				{"tax_workshop_id": self.doc.tax_workshop_id or ""},
				self.doc.name,
			)
			for record in c.later(self.doc.payroll_month, self.belongs):
				if record.name not in done and self.here(record):
					self.add_later(record)
		rows = [self.finish(employee, row) for employee, row in self.people_rows.items() if self.counts(row)]
		if not rows:
			self.problems.append(
				_("Nobody has pay in {0} for this list.").format(self.doc.payroll_month)
				if self.doc.kind == MAIN
				else _("No later calculation added anything to {0} that is not listed yet.").format(
					self.doc.payroll_month
				)
			)
		return rows, self.problems

	def here(self, record):
		return self.sites.tax_workshop(record.site) == (self.doc.tax_workshop_id or "")

	def row(self, record):
		row = self.people_rows.setdefault(
			record.employee, {key: 0 for key in AMOUNTS} | {"records": [], "first_day": None, "status": None}
		)
		row["records"].append(record.name)
		return row

	def add_month(self, record):
		snapshot, result = record.snapshot, record.result
		row = self.row(record)
		row["days"] += sum(segment.days for segment in snapshot.segments)
		for segment in snapshot.segments:
			if row["first_day"] is None or segment.first_day < row["first_day"]:
				row["first_day"] = segment.first_day
		row["status"] = snapshot.tax_status
		taxed_earlier = {line.belongs_to for line in record.lines if line.rule == m.TAX and line.belongs_to}
		earned = self.add_earnings(
			row, record, lambda line: not line.belongs_to or line.belongs_to not in taxed_earlier
		)
		row["taxable"] += result.taxable
		row["tax"] += result.tax
		row["deducted"] += earned - result.taxable

	def add_later(self, record):
		row = self.row(record)
		row["status"] = row["status"] or record.snapshot.tax_status
		earned = self.add_earnings(row, record, lambda line: line.belongs_to == self.belongs)
		for entry in record.result.taxed_earlier:
			if (entry.year, entry.month) == tuple(self.month):
				row["taxable"] += entry.taxable
				row["tax"] += entry.tax
		row["deducted"] += max(earned - row["taxable"], 0)

	def add_earnings(self, row, record, wanted):
		"""Adds the record's earnings of this list. Returns their taxable part."""
		taxable = 0
		for line in record.lines:
			if line.side != c.EARNING or not wanted(line):
				continue
			amount = int(line.amount)
			item = self.items.item(record.policy, line.salary_component)
			column = COLUMNS.get(item.tax_column)
			if not column:
				self.problem(
					_("The policy {0} does not say in which column of the tax list {1} goes.").format(
						record.policy, line.salary_component
					)
				)
				continue
			row[column] += amount
			row["total_pay"] += amount
			part = int(line.taxable or 0)
			taxable += part
			if amount != part:
				row[EXEMPT.get(item.tax, "exempt_items")] += amount - part
		return taxable

	def problem(self, message):
		if message not in self.problems:
			self.problems.append(message)

	def counts(self, row):
		return any(row[key] for key in ("total_pay", "taxable", "tax"))

	def finish(self, employee, row):
		person = self.people.get(employee)
		first_day = row.pop("first_day")
		status = row.pop("status")
		out = {
			**self.people.identity(employee),
			"job_title": person.ir_sso_job_title or person.designation,
			"tax_status": _(STATUS.get(status, status or "")),
			"start_date": c.day(self.start, first_day) if first_day else None,
			"end_date": c.end_of_work(person, self.start, self.end),
			**row,
			"records": " ".join(row["records"]),
		}
		missing = [
			_(label)
			for field, label in (
				("national_code", "National Code"),
				("first_name", "First Name"),
				("last_name", "Last Name"),
			)
			if not out.get(field)
		]
		if missing:
			self.problem(_("{0} has no {1}.").format(employee, ", ".join(missing)))
		return out
