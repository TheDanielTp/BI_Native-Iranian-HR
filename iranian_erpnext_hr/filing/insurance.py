"""The insurance list of a workshop, contract row and month (design 10.1).

The main list has the month's own records. A supplementary list has what later records (recalculations, settlements of
claims) added to the month and that no submitted list of the month has yet. Rows come from the calculation lines, so a
person on two contract rows of one workshop is split where the calculation split the contributions.
"""

from fractions import Fraction

from frappe import _
from frappe.utils import getdate

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.rounding import to_rial
from iranian_erpnext_hr.filing import INSURANCE_LIST, MAIN
from iranian_erpnext_hr.filing import common as c

SHARES = tuple(c.INSURANCE_RULES.values())
AMOUNTS = (
	"days",
	"monthly_wage",
	"benefits",
	"insurable",
	"base",
	"total_pay",
	*SHARES,
	"seniority",
	"marriage",
)
WAGE, BENEFITS = "Wage", "Benefits"
REQUIRED = (
	("insurance_number", "Insurance Number"),
	("national_code", "National Code"),
	("first_name", "First Name"),
	("last_name", "Last Name"),
	("father_name", "Father's Name"),
	("birth_date", "Birth Date"),
	("gender", "Sex"),
	("job_title", "Job Title"),
	("job_code", "Job Code"),
)


OVERDUE_THIS_YEAR, OVERDUE_EARLIER = "Overdue to This Year", "Overdue to Earlier Years"


def overdue_kind(kind, year, today=None):
	"""How the SSO sorts a supplementary list: what later records added to a month of this Jalali year, or of an earlier
	one (design 15.4, P2). A main list is the month's own and is not overdue."""
	if kind == MAIN:
		return None
	from rahparvaz.localization.calendar import to_jalali

	return OVERDUE_EARLIER if year < to_jalali(getdate(today)).year else OVERDUE_THIS_YEAR


def build(doc):
	"""``(rows, problems, rates)`` of a list, from the records."""
	return Builder(doc).run()


class Builder:
	def __init__(self, doc):
		self.doc = doc
		self.sites, self.items, self.people = c.Sites(), c.Items(), c.People()
		self.start, self.end = c.month_dates(doc.payroll_month)
		self.belongs = c.belongs_to(doc.payroll_month)
		self.problems, self.rates, self.people_rows = [], {}, {}

	def run(self):
		if self.doc.kind == MAIN:
			for record in c.records(self.doc.payroll_month):
				self.add_month(record)
		else:
			done = c.listed(
				INSURANCE_LIST,
				self.doc.payroll_month,
				{"workshop": self.doc.workshop, "contract_row": self.doc.contract_row or ("is", "not set")},
				self.doc.name,
			)
			for record in c.later(self.doc.payroll_month, self.belongs):
				if record.name not in done:
					self.add_later(record)
		rows = [self.finish(row) for row in self.people_rows.values() if self.counts(row)]
		if not rows:
			self.problems.append(
				_("Nobody is insured in this workshop in {0}.").format(self.doc.payroll_month)
				if self.doc.kind == MAIN
				else _("No later calculation added anything to {0} that is not listed yet.").format(
					self.doc.payroll_month
				)
			)
		return rows, self.problems, self.rates

	def here(self, site, workshop):
		return workshop == self.doc.workshop and self.sites.contract_row(site) == (
			self.doc.contract_row or None
		)

	def row(self, record):
		if record.employee not in self.people_rows:
			self.people_rows[record.employee] = {key: 0 for key in AMOUNTS} | {
				"records": [],
				"first_day": None,
				"wage_lines": 0,
				"bases": [],
			}
		row = self.people_rows[record.employee]
		row["records"].append(record.name)
		row["policy"] = record.get("policy") or row.get("policy")
		return row

	# ---- the month's own records

	def add_month(self, record):
		snapshot, result = record.snapshot, record.result
		row = self.row(record)
		days = 0
		for segment in snapshot.segments:
			if segment.insurance_status != m.INSURED:
				continue
			for work in segment.work:
				if self.here(work.site, work.workshop) and work.days_insured:
					days += work.days_insured
					if row["first_day"] is None or segment.first_day < row["first_day"]:
						row["first_day"] = segment.first_day
		row["days"] += days
		insured_earlier = {
			line.belongs_to for line in record.lines if line.rule in c.INSURANCE_RULES and line.belongs_to
		}
		shares = self.add_lines(
			row, record, lambda line: not line.belongs_to or line.belongs_to not in insured_earlier
		)
		insured = result.insured.get(self.doc.workshop)
		if insured:
			whole = sum(
				int(line.amount)
				for line in record.lines
				if line.rule == m.INSURANCE_EMPLOYEE
				and line.workshop == self.doc.workshop
				and not line.belongs_to
			)
			part = Fraction(shares, whole) if whole else Fraction(1)
			row["bases"].append(to_rial(insured.base * part))
		self.remember_rates(snapshot)

	# ---- what later records added

	def add_later(self, record):
		row = self.row(record)
		self.add_lines(row, record, lambda line: line.belongs_to == self.belongs)
		rate = self.rate(record.snapshot)
		if rate:
			row["bases"].append(to_rial(Fraction(row["employee_share"]) / rate))

	def add_lines(self, row, record, wanted):
		"""Adds the record's lines of this list. Returns the employee share they hold."""
		shares = 0
		for line in record.lines:
			if not wanted(line) or not self.here(line.site or record.site, line.workshop):
				continue
			amount = int(line.amount)
			if line.rule in c.INSURANCE_RULES:
				row[c.INSURANCE_RULES[line.rule]] += amount
				if line.rule == m.INSURANCE_EMPLOYEE:
					shares += amount
				continue
			if line.side != c.EARNING:
				continue
			row["total_pay"] += amount
			insurable = int(line.insurable or 0)
			if not insurable:
				continue
			row["insurable"] += insurable
			item = self.items.item(record.policy, line.salary_component)
			if item.insurance_column == WAGE:
				row["wage_lines"] += insurable
			elif item.insurance_column != BENEFITS:
				self.problem(
					_("The policy {0} does not say in which column of the insurance list {1} goes.").format(
						record.policy, line.salary_component
					)
				)
			if line.rule == m.SENIORITY:
				row["seniority"] += insurable
			elif line.rule == m.MARRIAGE:
				row["marriage"] += insurable
		return shares

	def remember_rates(self, snapshot):
		if self.rates:
			return
		parameters = next(iter(snapshot.insurance_parameters.values()), None)
		if parameters:
			self.rates = {
				"employee_rate": float(parameters.employee_rate * 100),
				"employer_rate": float(parameters.employer_rate * 100),
				"unemployment_rate": float(parameters.unemployment_rate * 100),
			}
		workshop = snapshot.workshops.get(self.doc.workshop)
		self.rates["employer_relief"] = float(workshop.employer_relief * 100) if workshop else 0

	def rate(self, snapshot):
		parameters = next(iter(snapshot.insurance_parameters.values()), None)
		return parameters and parameters.employee_rate

	def problem(self, message):
		if message not in self.problems:
			self.problems.append(message)

	# ---- one row per person

	def counts(self, row):
		return any(row[key] for key in ("days", "insurable", *SHARES))

	def finish(self, row):
		employee = next(key for key, value in self.people_rows.items() if value is row)
		person = self.people.get(employee)
		# a later record of the month knows the earlier ones, so the largest base is the month's
		base = max(row.pop("bases"), default=0) if self.doc.kind == MAIN else sum(row.pop("bases"))
		wage = row.pop("wage_lines")
		first_day = row.pop("first_day")
		policy = row.pop("policy", None)
		out = {
			**self.people.identity(employee),
			"father_name": person.ir_father_name,
			"certificate_number": person.ir_certificate_number,
			"certificate_place": person.ir_certificate_place,
			"birth_date": person.date_of_birth,
			"gender": person.gender,
			"nationality": person.ir_nationality,
			"job_title": person.ir_sso_job_title or person.designation,
			"job_code": self.people.job_code(person),
			"start_date": c.day(self.start, first_day) if first_day else None,
			"end_date": c.end_of_work(person, self.start, self.end, policy),
			**row,
			"base": base,
			"monthly_wage": wage,
			"benefits": row["insurable"] - wage,
			"daily_wage": to_rial(Fraction(wage, row["days"])) if row["days"] else 0,
			"records": " ".join(row["records"]),
		}
		missing = [_(label) for field, label in REQUIRED if not out.get(field)]
		if missing:
			self.problem(
				_("{0} has no {1}.").format(
					f"{person.first_name or ''} {person.last_name or ''}".strip() or employee,
					", ".join(missing),
				)
			)
		return out
