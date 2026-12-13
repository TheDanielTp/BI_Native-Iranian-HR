import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now_datetime

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.checks import check_policy
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.setup import standard_items
from iranian_erpnext_hr.snapshot import choices, messages, versions


class PayrollPolicy(Document):
	"""What the company chooses where the law leaves a choice or is disputed. Nothing is preselected, and a policy with an
	unanswered question cannot be submitted."""

	def validate(self):
		if self.effective_from and getdate(self.effective_from) != PayrollMonth.of(self.effective_from).start:
			frappe.throw(_("A payroll policy starts on the first day of a Jalali month."))
		for row in self.items:
			self.validate_component(row)

	def validate_component(self, row):
		needed = choices.component_type(choices.RULES[row.rule])
		actual = frappe.get_cached_value("Salary Component", row.salary_component, "type")
		if actual != needed:
			frappe.throw(
				_("Row {0}: the rule {1} needs a pay item of the type {2}, but {3} is {4}.").format(
					row.idx, _(row.rule), _(needed), row.salary_component, _(actual)
				)
			)

	def before_submit(self):
		if missing := self.unanswered():
			frappe.throw("<br>".join(missing), title=_("Unanswered Questions"))
		try:
			check_policy(versions.policy(self))
		except CalculationError as error:
			messages.throw(error, _("Payroll Policy"))
		self.submitted_on = now_datetime()

	def unanswered(self):
		required = {*choices.QUESTIONS, "decided_by", "basis"}
		if self.allowances_in_tax == "Exempt up to the Approved Amount":
			required.add("allowances_exempt_from")
		if self.holiday_work == choices.WITH_PREMIUM:
			required.add("holiday_premium_basis")
		for switch, days in (
			("resignation_severance", "resignation_days"),
			("death_severance", "death_days"),
		):
			if self.get(switch) == choices.DAYS_BELOW:
				required.add(days)
		missing = []
		for field in self.meta.fields:  # in the order of the form
			if field.fieldname in required and not self.get(field.fieldname):
				part_time = field.fieldname.startswith("part_time_")
				missing.append((f"{_('Part-Time Staff')}: " if part_time else "") + _(field.label))
		for row in self.items:
			if choices.RULES[row.rule] not in m.CALCULATED:
				name = frappe.utils.escape_html(row.salary_component)
				missing += [
					f"{name}: {_(label)}"
					for label, answer in (("Insurance", row.insurance), ("Tax", row.tax))
					if not answer
				]
		present = {choices.RULES[row.rule] for row in self.items}
		for label in (
			"Base Wage",
			"Employee Insurance",
			"Employer Insurance",
			"Unemployment Insurance",
			"Salary Tax",
		):
			if choices.RULES[label] not in present:
				missing.append(_("A pay item with the rule {0}").format(_(label)))
		return missing

	def on_submit(self):
		locks.version_changed(self)

	def before_cancel(self):
		versions.refuse_if_used(self)

	def on_cancel(self):
		locks.version_changed(self)

	@frappe.whitelist()
	def add_standard_items(self) -> None:
		"""Offer the usual pay items. What depends on an open legal question stays empty."""
		self.check_permission("write")
		present = {row.salary_component for row in self.items}
		for item in standard_items.ITEMS:
			component = standard_items.ensure_component(item)
			if component not in present:
				self.append("items", {"salary_component": component, **item.row})
