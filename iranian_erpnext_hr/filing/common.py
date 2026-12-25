"""What both lists read: the month's records, the lines later records added to it, people and pay items."""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import getdate

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.personnel import SUSPENSION, terms
from iranian_erpnext_hr.records import ACTIVE, LINE, RECORD, store
from iranian_erpnext_hr.snapshot.choices import LAST_DAY_BEFORE

INSURANCE_RULES = {
	m.INSURANCE_EMPLOYEE: "employee_share",
	m.INSURANCE_EMPLOYER: "employer_share",
	m.INSURANCE_UNEMPLOYMENT: "unemployment_share",
}
EARNING = "Earning"


def jalali(payroll_month):
	"""``PayrollMonth(year, month)`` of a Payroll Month."""
	return frappe.get_cached_doc("Payroll Month", payroll_month).jalali


def belongs_to(payroll_month):
	"""The ``belongs_to`` text of a calculation line for a Payroll Month."""
	return str(jalali(payroll_month))


def records(payroll_month):
	"""The month's own approved records (not recalculations of it), with snapshot, result and lines, by person."""
	found = frappe.get_all(
		RECORD,
		filters={"payroll_month": payroll_month, "status": ACTIVE, "recalculation": ("is", "not set")},
		fields=["name", "employee", "employee_name", "site", "policy"],
		order_by="employee asc, creation asc",
	)
	return _with_lines(found)


def later(payroll_month, belongs):
	"""Approved records of other months or recalculations that add to this month, with their lines for it."""
	parents = frappe.get_all(
		LINE,
		filters={"parenttype": RECORD, "belongs_to": belongs},
		pluck="parent",
		distinct=True,
	)
	found = frappe.get_all(
		RECORD,
		filters={"name": ("in", parents or [""]), "status": ACTIVE},
		fields=["name", "employee", "employee_name", "site", "policy", "payroll_month", "recalculation"],
		order_by="employee asc, creation asc",
	)
	found = [record for record in found if record.payroll_month != payroll_month or record.recalculation]
	return _with_lines(found)


def _with_lines(found):
	lines = frappe.get_all(
		LINE,
		filters={"parenttype": RECORD, "parent": ("in", [record.name for record in found] or [""])},
		fields=[
			"parent",
			"side",
			"salary_component",
			"amount",
			"rule",
			"site",
			"workshop",
			"belongs_to",
			"insurable",
			"taxable",
		],
		order_by="idx asc",
	)
	by_record = {}
	for line in lines:
		by_record.setdefault(line.parent, []).append(line)
	for record in found:
		record.lines = by_record.get(record.name, [])
		record.snapshot, record.result = store.read(record.name)
	return found


def listed(doctype, payroll_month, filters, leave_out=None):
	"""Records already in a submitted list of the month with these header values."""
	names = set()
	for doc in frappe.get_all(
		doctype,
		filters={"payroll_month": payroll_month, "docstatus": 1, "name": ("!=", leave_out or ""), **filters},
		pluck="name",
	):
		for text in frappe.get_all(f"{doctype} Row", {"parent": doc, "parenttype": doctype}, pluck="records"):
			names.update((text or "").split())
	return names


class People:
	FIELDS = (
		"name",
		"employee_name",
		"first_name",
		"last_name",
		"gender",
		"date_of_birth",
		"relieving_date",
		"ir_national_code",
		"ir_father_name",
		"ir_certificate_number",
		"ir_certificate_place",
		"ir_nationality",
		"ir_insurance_number",
		"ir_sso_job_title",
		"ir_sso_job_code",
		"designation",
	)

	def __init__(self):
		self.cache, self.codes = {}, {}

	def job_code(self, person):
		"""The person's own insurance job code, else the one of the designation (design 15.4, P3)."""
		if person.ir_sso_job_code or not person.designation:
			return person.ir_sso_job_code
		if person.designation not in self.codes:
			self.codes[person.designation] = frappe.db.get_value(
				"Designation", person.designation, "ir_sso_job_code"
			)
		return self.codes[person.designation]

	def get(self, employee):
		if employee not in self.cache:
			self.cache[employee] = frappe.db.get_value("Employee", employee, self.FIELDS, as_dict=True)
		return self.cache[employee]

	def identity(self, employee):
		person = self.get(employee)
		return {
			"employee": employee,
			"employee_name": person.employee_name,  # fetch_from does not run for rows set on the server
			"first_name": person.first_name,
			"last_name": person.last_name,
			"national_code": person.ir_national_code,
			"insurance_number": person.ir_insurance_number,
		}


class Items:
	"""How each pay item of a policy is listed: (insurance column, tax column, tax treatment)."""

	def __init__(self):
		self.cache = {}

	def of(self, policy):
		if policy not in self.cache:
			self.cache[policy] = {
				row.salary_component: row
				for row in frappe.get_all(
					"Payroll Policy Item",
					filters={"parent": policy, "parenttype": "Payroll Policy"},
					fields=["salary_component", "rule", "insurance_column", "tax_column", "tax"],
				)
			}
		return self.cache[policy]

	def item(self, policy, component):
		return self.of(policy).get(component) or frappe._dict()


class Sites:
	def __init__(self):
		self.cache = {}

	def get(self, site):
		if site not in self.cache:
			self.cache[site] = (
				frappe.db.get_value("Payroll Site", site, ["workshop", "contract_row"], as_dict=True)
				or frappe._dict()
			)
		return self.cache[site]

	def contract_row(self, site):
		return self.get(site).contract_row or None

	def tax_workshop(self, site):
		workshop = self.get(site).workshop
		return (workshop and frappe.get_cached_value("Insurance Workshop", workshop, "tax_workshop_id")) or ""


def month_dates(payroll_month):
	start, end = frappe.db.get_value("Payroll Month", payroll_month, ["start_date", "end_date"])
	return getdate(start), getdate(end)


def day(start, number):
	return start + timedelta(days=number - 1)


def end_of_work(person, start, end, policy=None):
	"""The leaving date of the month. A suspension gives one only if the policy says so (design 15.9, R10)."""
	left = person.relieving_date and getdate(person.relieving_date)
	if left and start <= left <= end:
		return left
	if policy and frappe.get_cached_value("Payroll Policy", policy, "suspension_leaving") == LAST_DAY_BEFORE:
		for order in terms.orders_of(person.name, end + timedelta(days=1)):
			day = getdate(order.effective_from) - timedelta(days=1)
			if order.kind == SUSPENSION and start <= day <= end:
				return day
	return None


def check_header(doc):
	month = frappe.db.get_value("Payroll Month", doc.payroll_month, ["company", "status"], as_dict=True)
	if month.company != doc.company:
		frappe.throw(_("{0} is not a month of {1}.").format(doc.payroll_month, doc.company))
	if not frappe.db.exists("Payroll Posting", {"payroll_month": doc.payroll_month, "docstatus": 1}):
		frappe.throw(
			_("{0} is not posted yet. The lists are made from a posted month.").format(doc.payroll_month)
		)
