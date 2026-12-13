import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from iranian_erpnext_hr.attendance import leave
from iranian_erpnext_hr.personnel import FEES, LABOUR_SUPPLY

CONTRACT = "Employment Contract"


class YearlyLeaveAllocation(Document):
	"""The yearly leave of a Jalali year for everybody who has none yet (design 12). Submitting makes the HRMS Leave
	Allocations; a person who joins later is allocated by another one."""

	def validate(self):
		self.leave_type = leave.yearly_type(self.company)
		if not self.leave_type:
			frappe.throw(
				_("Name the yearly leave type in the Payroll Company Settings of {0} first.").format(
					self.company
				)
			)
		if not 1300 < (self.year or 0) < 1600:
			frappe.throw(_("{0} is not a Jalali year.").format(self.year))
		seen = set()
		for row in self.rows:
			if row.employee in seen:
				frappe.throw(_("{0} is listed twice.").format(row.employee))
			seen.add(row.employee)
			self.work_out(row)
		self.number_of_people = len(self.rows)
		self.total_days = flt(sum(flt(row.total) for row in self.rows), leave.PRECISION)

	def work_out(self, row):
		def wrong(message):
			frappe.throw(_("Row {0} ({1}): {2}").format(row.idx, row.employee_name or row.employee, message))

		person = frappe.db.get_value("Employee", row.employee, ["company", "employee_name"], as_dict=True)
		row.employee_name = person.employee_name
		if person.company != self.company:
			wrong(_("The person is employed by another company."))
		if other := self.allocated(row.employee):
			wrong(_("{0} already allocates this year.").format(other))
		_first, last = leave.year_of(self.year)
		row.from_date, row.entitled = leave.entitlement(row.employee, self.year)
		if not row.from_date:
			wrong(_("Has no contract under the Labour Code in this year."))
		row.to_date = last
		row.carried, row.above_limit = leave.carried(row.employee, self.leave_type, self.year)
		row.total = flt(flt(row.entitled) + flt(row.carried), leave.PRECISION)
		if row.total <= 0:
			wrong(_("Took more leave last year than this year gives. Correct the balance first."))

	def allocated(self, employee):
		"""What already allocates the year's yearly leave to a person."""
		first, last = leave.year_of(self.year)
		allocation = frappe.db.get_value(
			"Leave Allocation",
			{
				"employee": employee,
				"leave_type": self.leave_type,
				"docstatus": 1,
				"from_date": ("<=", last),
				"to_date": (">=", first),
			},
		)
		if allocation:
			return allocation
		parent = frappe.qb.DocType(self.doctype)
		row = frappe.qb.DocType("Yearly Leave Allocation Row")
		found = (
			frappe.qb.from_(row)
			.join(parent)
			.on(parent.name == row.parent)
			.select(parent.name)
			.where(
				(row.employee == employee)
				& (parent.year == self.year)
				& (parent.docstatus < 2)
				& (parent.name != (self.name or ""))
			)
			.limit(1)
			.run(pluck=True)
		)
		return found[0] if found else None

	@frappe.whitelist()
	def list_employees(self) -> None:
		"""Add everybody employed in the year under the Labour Code who has no allocation yet."""
		self.check_permission("write" if not self.is_new() else "create")
		if self.docstatus or not self.company or not self.year:
			return
		self.leave_type = leave.yearly_type(self.company)
		first, last = leave.year_of(self.year)
		self.set("rows", [row for row in self.rows if row.employee])  # a new form brings an empty row
		listed = {row.employee for row in self.rows}
		people = {
			row.employee
			for row in frappe.get_all(
				CONTRACT,
				{"company": self.company, "docstatus": 1, "from_date": ("<=", last)},
				["employee", "kind"],
			)
			if row.kind not in (*FEES, LABOUR_SUPPLY)
		}
		for employee in sorted(people - listed):
			if leave.employed(employee, first, last) and not (self.leave_type and self.allocated(employee)):
				self.append(
					"rows",
					{
						"employee": employee,
						"employee_name": frappe.get_cached_value("Employee", employee, "employee_name"),
					},
				)
		self.number_of_people = len(self.rows)

	def before_submit(self):
		if not self.rows:
			frappe.throw(_("Nobody is listed."))

	def on_submit(self):
		for row in self.rows:
			allocation = frappe.get_doc(
				{
					"doctype": "Leave Allocation",
					"employee": row.employee,
					"leave_type": self.leave_type,
					"from_date": row.from_date,
					"to_date": row.to_date,
					"new_leaves_allocated": row.total,
					"carry_forward": 0,
					"description": _("{0}: {1} days of the year and {2} carried").format(
						self.name, row.entitled, row.carried
					),
				}
			)
			allocation.flags.ignore_permissions = True
			allocation.insert().submit()
			row.db_set("leave_allocation", allocation.name)

	def on_cancel(self):
		for row in self.rows:
			if (
				row.leave_allocation
				and frappe.db.get_value("Leave Allocation", row.leave_allocation, "docstatus") == 1
			):
				allocation = frappe.get_doc("Leave Allocation", row.leave_allocation)
				allocation.flags.ignore_permissions = True
				allocation.cancel()
