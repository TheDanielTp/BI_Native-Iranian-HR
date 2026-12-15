"""The insurance list of a workshop, contract row and month (design 10.1). It is built from the calculation records each
time it is saved, and kept as it was once submitted."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from iranian_erpnext_hr.filing import CHECKED, INSURANCE_LIST, MAIN, SUPPLEMENTARY, insurance, state
from iranian_erpnext_hr.filing import common as c

TOTALS = {
	"total_days": "days",
	"total_wage": "monthly_wage",
	"total_benefits": "benefits",
	"total_insurable": "insurable",
	"total_base": "base",
	"total_pay": "total_pay",
	"employee_share": "employee_share",
	"employer_share": "employer_share",
	"unemployment_share": "unemployment_share",
}


class InsuranceList(Document):
	def validate(self):
		c.check_header(self)
		if (
			self.contract_row
			and frappe.db.get_value("Insurance Contract Row", self.contract_row, "workshop") != self.workshop
		):
			frappe.throw(_("{0} is not a contract row of {1}.").format(self.contract_row, self.workshop))
		if frappe.db.get_value("Insurance Workshop", self.workshop, "company") != self.company:
			frappe.throw(_("{0} is not a workshop of {1}.").format(self.workshop, self.company))
		self.set_header()
		self.set_number()
		self.build()

	def set_header(self):
		workshop = frappe.db.get_value(
			"Insurance Workshop",
			self.workshop,
			["workshop_code", "title", "employer_name", "branch_code", "address"],
			as_dict=True,
		)
		self.update(
			{
				"workshop_code": workshop.workshop_code,
				"workshop_title": workshop.title,
				"employer_name": workshop.employer_name,
				"branch_code": workshop.branch_code,
				"address": workshop.address,
				"year": c.jalali(self.payroll_month).year,
				"month": c.jalali(self.payroll_month).month,
				"overdue_kind": insurance.overdue_kind(self.kind, c.jalali(self.payroll_month).year),
				"commission_rate": frappe.db.get_value(
					"Insurance Contract Row", self.contract_row, "commission_rate"
				)
				if self.contract_row
				else 0,
			}
		)

	def key(self):
		return {"workshop": self.workshop, "contract_row": self.contract_row or ("is", "not set")}

	def set_number(self):
		if self.kind == MAIN:
			self.list_number = 0
		elif self.docstatus == 0:
			self.list_number = 1 + frappe.db.count(
				INSURANCE_LIST,
				{"payroll_month": self.payroll_month, "docstatus": 1, "kind": SUPPLEMENTARY, **self.key()},
			)

	def build(self):
		rows, problems, rates = insurance.build(self)
		self.update(rates)
		self.set("rows", rows)
		self.set("problems", [{"message": message} for message in problems])
		self.number_of_people = len(rows)
		for total, field in TOTALS.items():
			self.set(total, sum(row[field] for row in rows))
		self.total_contributions = self.employee_share + self.employer_share + self.unemployment_share
		self.built_on = now_datetime()

	def before_submit(self):
		state.check_main_unique(self, self.key())
		if self.problems:
			frappe.throw(
				"<br>".join(row.message for row in self.problems), title=_("The List Is Not Complete")
			)
		self.status = CHECKED

	def before_cancel(self):
		state.refuse_cancel(self)

	@frappe.whitelist()
	def accept(self, accepted_on: str, acceptance_number: str):
		return state.accept(self, accepted_on, acceptance_number)
