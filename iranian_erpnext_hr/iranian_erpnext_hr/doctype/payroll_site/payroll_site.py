import frappe
from frappe import _
from frappe.model.document import Document

from iranian_erpnext_hr.personnel import names, periods


class PayrollSite(Document):
	"""Where a person works (محل خدمت). It decides the insurance list and where the cost belongs."""

	def autoname(self):
		self.name = names.company_name(self)

	def validate(self):
		periods.check_order(self, self.title)
		names.check_company(self, "cost_center", "project", "workshop", "contract_row")
		if frappe.db.get_value("Cost Center", self.cost_center, "is_group"):
			frappe.throw(_("{0} is a group. Choose a cost center without children.").format(self.cost_center))
		if self.contract_row and self.workshop != frappe.db.get_value(
			"Insurance Contract Row", self.contract_row, "workshop"
		):
			frappe.throw(_("The contract row {0} belongs to another workshop.").format(self.contract_row))
		if not self.is_new() and (
			self.has_value_changed("workshop") or self.has_value_changed("contract_row")
		):
			self.refuse_change_after_payroll()

	def refuse_change_after_payroll(self):
		"""Months that are paid were insured with this workshop."""
		order, slip = frappe.qb.DocType("Personnel Order"), frappe.qb.DocType("Salary Slip")
		paid = (
			frappe.qb.from_(order)
			.join(slip)
			.on((slip.employee == order.employee) & (slip.end_date >= order.effective_from))
			.select(slip.name)
			.where((order.site == self.name) & (order.docstatus == 1) & (slip.docstatus == 1))
			.limit(1)
			.run()
		)
		if paid:
			frappe.throw(
				_(
					"People were already paid on this site, so its workshop and contract row stay. Make a new site and transfer them."
				)
			)

	def is_open(self, first, last=None):
		"""Whether people can work here from ``first`` to ``last``; without ``last`` only the first day counts."""
		return periods.covers({"from_date": self.from_date or first, "to_date": self.to_date}, first) and (
			not last or not self.to_date or frappe.utils.getdate(self.to_date) >= last
		)
