import frappe
from frappe import _
from frappe.model.document import Document

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.inputs import amounts, sheet
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.calculation import jalali
from iranian_erpnext_hr.personnel import appraisal, terms
from iranian_erpnext_hr.snapshot import choices, versions

VOUCHERS = ("Journal Entry", "Purchase Invoice", "Payment Entry")


class PayrollItemBatch(sheet.SheetInput, Document):
	"""Single amounts of a month for many people: bonuses, productivity pay, and benefits that were already handed over."""

	TABLE = sheet.Table(
		"Payroll Item Batch Row", ("salary_component", "amount", "site", "note"), key=("salary_component",)
	)

	def validate(self):
		self.company = frappe.db.get_value(locks.MONTH, self.payroll_month, "company")
		locks.check_open(self.payroll_month, self.title)
		self.find_voucher()
		appraisal.check(self)
		self.items = self.possible_items()
		for row in self.rows:
			self.check_row(row)
		self.total = sum(row.amount for row in self.rows)
		self.number_of_people = len({row.employee for row in self.rows})

	def find_voucher(self):
		"""Payroll has no access to the vouchers of accounting, so the number is typed in and looked up here."""
		self.voucher_type = None
		if self.mode != amounts.ALREADY_PAID:
			self.voucher = None
			return
		if not self.voucher:
			frappe.throw(_("Enter the voucher that paid it."))
		self.voucher = self.voucher.strip()
		for doctype in VOUCHERS:
			if frappe.db.exists(doctype, {"name": self.voucher, "company": self.company, "docstatus": 1}):
				self.voucher_type = doctype
				return
		frappe.throw(
			_("{0} is no submitted Journal Entry, Purchase Invoice or Payment Entry of {1}.").format(
				self.voucher, self.company
			)
		)

	def possible_items(self):
		policy = versions.policy_of(self.company, jalali(self.payroll_month))
		return {
			row.salary_component: choices.RULES[row.rule]
			for row in frappe.get_cached_doc(versions.POLICY, policy).items
		}

	def check_row(self, row):
		def wrong(message):
			frappe.throw(_("Row {0} ({1}): {2}").format(row.idx, row.employee_name or row.employee, message))

		person = frappe.db.get_value("Employee", row.employee, ["company", "employee_name"], as_dict=True)
		row.employee_name = person.employee_name
		if person.company != self.company:
			wrong(_("The person is employed by another company."))
		row.salary_component = row.salary_component or self.salary_component
		if not row.salary_component:
			wrong(_("The pay item is missing."))
		if row.amount <= 0 or row.amount != int(row.amount):
			wrong(_("The amount must be a whole number of rials above zero."))
		if row.site and frappe.get_cached_value("Payroll Site", row.site, "company") != self.company:
			wrong(_("{0} is a site of another company.").format(row.site))
		kind, rule = amounts.component_type(row.salary_component), self.items.get(row.salary_component)
		if kind == "Deduction":
			if self.mode == amounts.ALREADY_PAID:
				wrong(_("A deduction cannot have been given already."))
			if rule:
				wrong(_("{0} is calculated and cannot be entered.").format(row.salary_component))
		elif kind != "Earning" or not rule:
			wrong(_("The payroll policy does not say how {0} is treated.").format(row.salary_component))
		elif rule != m.GIVEN:
			wrong(_("{0} is calculated and cannot be entered.").format(row.salary_component))

	@frappe.whitelist()
	def fill_from_appraisal(self) -> None:
		"""Lists everybody of the month whose submitted appraisal brings an amount. Rows of other people and items stay."""
		self.check_permission("write" if self.name and not self.is_new() else "create")
		if self.docstatus:
			return
		if not (self.payroll_month and self.appraisal_cycle and self.salary_component):
			frappe.throw(
				_("Choose the month, the pay item for new rows, the Appraisal Cycle and the Appraisal Scale.")
			)
		self.company = frappe.db.get_value(locks.MONTH, self.payroll_month, "company")
		appraisal.check(self)
		results = appraisal.Results(self.company, self.appraisal_cycle, self.appraisal_scale)
		listed = {}
		for employee in sorted(terms.people_of_month(self.company, jalali(self.payroll_month))):
			row, note = results.of(employee)
			if row and row.amount:
				listed[employee] = {
					"employee": employee,
					"employee_name": frappe.db.get_value("Employee", employee, "employee_name"),
					"salary_component": self.salary_component,
					"amount": row.amount,
					"note": note,
				}
		rows = [
			row
			for row in self.rows
			if row.salary_component != self.salary_component or row.employee not in listed
		]
		self.set("rows", [row for row in rows if row.employee])
		for values in listed.values():
			self.append("rows", values)
		if not listed:
			frappe.msgprint(_("Nobody matches."))

	def before_submit(self):
		if not self.rows:
			frappe.throw(_("The batch has no rows."))

	def before_cancel(self):
		locks.check_open(self.payroll_month, self.title)

	def on_trash(self):
		if self.docstatus == 0:
			locks.check_open(self.payroll_month, self.title)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def batch_items(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict
) -> list[list[str]]:
	"""Pay items whose amount is given, and deductions that are not calculated."""
	frappe.has_permission("Payroll Item Batch", "create", throw=True)
	month = filters.get("payroll_month")
	company = frappe.db.get_value(locks.MONTH, month, "company")
	rules = {
		row.salary_component: choices.RULES[row.rule]
		for row in frappe.get_cached_doc(versions.POLICY, versions.policy_of(company, jalali(month))).items
	}
	return [
		[row.name, _(row.type)]
		for row in frappe.get_all(
			"Salary Component",
			{"disabled": 0, "type": ("in", ("Earning", "Deduction")), "name": ("like", f"%{txt}%")},
			["name", "type"],
			order_by="type desc, name",
		)
		if (rules.get(row.name) == m.GIVEN if row.type == "Earning" else row.name not in rules)
	][start : start + page_len]
