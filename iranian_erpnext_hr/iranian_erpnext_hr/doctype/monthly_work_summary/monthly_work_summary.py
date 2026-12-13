import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html, getdate
from rahparvaz.localization.calendar import format_jalali

from iranian_erpnext_hr.attendance import propose
from iranian_erpnext_hr.inputs import sheet, times, work
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.calculation import jalali
from iranian_erpnext_hr.personnel import names, periods, terms
from iranian_erpnext_hr.problems import attempt
from iranian_erpnext_hr.snapshot.person import PersonMonth

TIMES = (*work.HOURS, "hourly_leave", "worked")
ABSENT = ("paid_leave", "unpaid_leave", "absence", "sso_paid_days")


class MonthlyWorkSummary(sheet.SheetInput, Document):
	"""What the people of a site did in a month. The payroll of the month reads it once it is submitted."""

	TABLE = sheet.Table(
		"Monthly Work Row",
		(
			"from_date",
			"to_date",
			"days",
			*ABSENT,
			"mission_days",
			*work.HOURS,
			"hourly_leave",
			"shift",
			"shift_days",
			"worked",
			"insured_days",
			"note",
		),
		key=("from_date",),
		times=TIMES,
	)

	def validate(self):
		self.company = frappe.db.get_value(locks.MONTH, self.payroll_month, "company")
		names.check_company(self, "site")
		self.check_month()
		self.refuse_second()
		self.month = jalali(self.payroll_month)
		for row in self.rows:
			self.check_row(row)
		self.refuse_overlap()
		self.number_of_people = len({row.employee for row in self.rows})

	def check_month(self):
		if not self.correction:
			locks.check_open(self.payroll_month, _("The work of the month"))
		elif frappe.db.get_value(locks.MONTH, self.payroll_month, "status") not in locks.FINAL:
			frappe.throw(
				_("Only a filed or closed month is corrected. Send {0} back instead.").format(
					self.payroll_month
				)
			)

	def refuse_second(self):
		if self.correction:
			return
		other = frappe.db.get_value(
			self.doctype,
			{
				"payroll_month": self.payroll_month,
				"site": self.site,
				"correction": 0,
				"docstatus": ("<", 2),
				"name": ("!=", self.name or ""),
			},
		)
		if other:
			frappe.throw(_("{0} is already the work summary of this month and site.").format(other))

	def check_row(self, row):
		def wrong(message):
			frappe.throw(_("Row {0} ({1}): {2}").format(row.idx, row.employee_name or row.employee, message))

		person = frappe.db.get_value("Employee", row.employee, ["company", "employee_name"], as_dict=True)
		row.employee_name = person.employee_name
		if person.company != self.company:
			wrong(_("The person is employed by another company."))
		row.from_date = getdate(row.from_date or self.month.start)
		row.to_date = getdate(row.to_date or self.month.end)
		if not self.month.start <= row.from_date <= row.to_date <= self.month.end:
			wrong(_("The dates are outside the month or in the wrong order."))
		length = (row.to_date - row.from_date).days + 1
		if not row.days and not self.correction:
			row.days = length
		if row.days > length:
			wrong(
				_("From {0} to {1} there are only {2} days.").format(
					format_jalali(row.from_date), format_jalali(row.to_date), length
				)
			)
		if sum(row.get(field) or 0 for field in ABSENT) > row.days:
			wrong(_("There are more days of leave and absence than days."))
		if bool(row.shift) != bool(row.shift_days):
			wrong(_("Enter the shifts and the shift days together."))
		for field in TIMES:
			try:
				row.set(field, times.clock(times.minutes(row.get(field))))
			except ValueError as error:
				wrong(f"{_(row.meta.get_label(field))}: {error}")
		employee = frappe.get_cached_doc("Employee", row.employee)
		row.warning = work.warning(row, terms.hard_job_on(employee, row.from_date))

	def refuse_overlap(self):
		people = {}
		for row in self.rows:
			people.setdefault(row.employee, []).append(row)
		for rows in people.values():
			periods.check_no_overlap(rows, rows[0].employee_name)

	def before_submit(self):
		if not self.rows:
			frappe.throw(_("The work summary has no rows."))
		wrong = []
		for employee in dict.fromkeys(row.employee for row in self.rows):
			_result, problem = attempt(lambda employee=employee: self.place(employee))
			if problem:
				wrong.append(escape_html(problem))
		if wrong:
			frappe.throw("<br>".join(wrong), title=_("Work Summary"))

	def place(self, employee):
		"""Whether the rows of a person fit the days on which the person is employed."""
		person = PersonMonth(employee, self.month)
		rows = [frappe._dict(row.as_dict(), site=self.site) for row in self.rows if row.employee == employee]
		work.WorkOfPerson(person, person.parts(), rows)

	def on_submit(self):
		self.remember_correction()

	def before_cancel(self):
		self.check_month()

	def on_cancel(self):
		self.remember_correction()

	def remember_correction(self):
		if self.correction:
			for employee in dict.fromkeys(row.employee for row in self.rows):
				locks.remember(self.payroll_month, self, employee)

	def on_trash(self):
		if self.docstatus == 0 and not self.correction:
			locks.check_open(self.payroll_month, _("The work of the month"))

	@frappe.whitelist()
	def list_employees(self) -> None:
		"""Add everybody who is missing. In a correction: the rows as they are now."""
		self.check_permission("write" if not self.is_new() else "create")
		if self.docstatus or not self.payroll_month or not self.site:
			return
		month, listed = jalali(self.payroll_month), {row.employee for row in self.rows}
		company = frappe.db.get_value(locks.MONTH, self.payroll_month, "company")
		people = {
			row.employee for row in terms.orders_of_month(company, month) if row.site == self.site
		} & terms.people_of_month(company, month)
		if self.correction:
			people |= set(self.people_with_work())
		for employee in sorted(people - listed):
			for values in self.present(employee) if self.correction else self.proposed(employee, month):
				self.append("rows", {"employee": employee, **values})
		for row in self.rows:
			row.employee_name = frappe.get_cached_value("Employee", row.employee, "employee_name")
		self.number_of_people = len({row.employee for row in self.rows})

	@frappe.whitelist()
	def propose(self) -> None:
		"""Fill in the rows from leave, missions, overtime approvals, attendance and check-ins (design 12)."""
		self.list_employees()
		if self.docstatus or not self.rows:
			return
		month = jalali(self.payroll_month)
		for row in self.rows:
			first, last = getdate(row.from_date or month.start), getdate(row.to_date or month.end)
			row.update({"from_date": first, "to_date": last, **propose.row(row.employee, first, last)})
		self.source = "Attendance"

	@frappe.whitelist(methods=["POST"])
	def still_correct(self) -> None:
		"""Leave or attendance changed after the summary was submitted, and somebody checked that it is still correct."""
		self.check_permission("submit")
		if self.docstatus != 1 or not self.outdated:
			return
		self.add_comment("Comment", _("Still correct after {0} changed.").format(self.outdated_by))
		self.db_set({"outdated": 0, "outdated_by": None})

	def people_with_work(self):
		summaries = frappe.get_all(
			self.doctype,
			{"payroll_month": self.payroll_month, "site": self.site, "docstatus": 1},
			pluck="name",
		)
		return frappe.get_all("Monthly Work Row", {"parent": ("in", summaries or [""])}, pluck="employee")

	def present(self, employee):
		for row in work.rows_of(employee, self.payroll_month, corrected=True):
			if row.site == self.site:
				yield {field: row.get(field) for field in self.TABLE.fields}

	def proposed(self, employee, month):
		"""A row for every part of the month in which the person belongs to this site."""
		parts, problem = attempt(lambda: PersonMonth(employee, month).parts())
		if problem:  # shown again when the inputs are approved
			yield {"from_date": month.start, "to_date": month.end, "days": month.days, "note": problem[:140]}
			return
		for part in parts:
			if part.terms.site == self.site:
				yield {
					"from_date": part.first,
					"to_date": part.last,
					"days": (part.last - part.first).days + 1,
				}
