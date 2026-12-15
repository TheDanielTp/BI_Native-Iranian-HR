import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.snapshot import versions

# what a subject needs before it can be submitted; 0 is an answer only where it is listed as optional
REQUIRED = {
	versions.WAGE: ("minimum_daily_wage", "child_days", "housing", "goods", "marriage"),
	versions.INSURANCE: (
		"employee_rate",
		"employer_rate",
		"unemployment_rate",
		"daily_minimum",
		"daily_maximum",
	),
	versions.TAX: ("brackets", "eid_twelfths", "non_cash_twelfths", "other_employer_rate"),
}
OPTIONAL = {
	versions.WAGE: (
		"seniority_per_day",
		"raise_rate",
		"raise_per_day",
		"tiers",
		"eid_days",
		"eid_cap_days",
		"yearly_leave_days",
		"hard_job_leave_days",
	),
	versions.TAX: ("reliefs",),
}


class PayrollParameterSet(Document):
	"""What the law fixes as a number. One document per announcement: a change is a new document, also when it applies
	backwards."""

	def validate(self):
		self.clear_other_subjects()
		self.validate_numbers()
		if self.subject == versions.TAX:
			self.validate_brackets()
			self.validate_reliefs()

	def clear_other_subjects(self):
		own = {*REQUIRED.get(self.subject, ()), *OPTIONAL.get(self.subject, ())}
		for fields in (*REQUIRED.values(), *OPTIONAL.values()):
			for fieldname in fields:
				if fieldname not in own:
					self.set(fieldname, [] if self.meta.get_field(fieldname).fieldtype == "Table" else 0)

	def validate_numbers(self):
		for doc in (self, *self.get("brackets"), *self.get("tiers"), *self.get("reliefs")):
			for field in doc.meta.get("fields", {"fieldtype": ("in", ("Currency", "Percent", "Int"))}):
				value = doc.get(field.fieldname) or 0
				if value < 0 or (field.fieldtype == "Percent" and value > 100):
					frappe.throw(_("{0} cannot be {1}.").format(_(field.label), value))
				if field.fieldtype == "Currency" and value != int(value):
					frappe.throw(_("{0} must be a whole number of rials.").format(_(field.label)))
		if self.daily_minimum and self.daily_maximum and self.daily_minimum > self.daily_maximum:
			frappe.throw(_("The minimum insurable wage is above the maximum."))
		if max(self.eid_twelfths or 0, self.non_cash_twelfths or 0) > 12:
			frappe.throw(_("A tax limit cannot be more than twelve twelfths."))

	def validate_brackets(self):
		limits = [row.above for row in self.brackets]
		if limits != sorted(set(limits)):
			frappe.throw(_("Each tax bracket must start above the one before it."))

	def validate_reliefs(self):
		"""What each relief kind does in this period (design 15.4, P1)."""
		seen = set()
		for row in self.reliefs:
			if row.relief_kind in seen:
				frappe.throw(_("{0} is in the reliefs twice.").format(row.relief_kind))
			seen.add(row.relief_kind)
			if row.effect == versions.REDUCED and not row.rate:
				frappe.throw(_("{0}: enter the reduction.").format(row.relief_kind))
			if row.effect == versions.EXEMPT_UP_TO and not row.amount:
				frappe.throw(_("{0}: enter the amount exempt a month.").format(row.relief_kind))
			if row.effect != versions.REDUCED:
				row.rate = 0
			if row.effect != versions.EXEMPT_UP_TO:
				row.amount = 0

	def before_submit(self):
		if missing := [field for field in REQUIRED[self.subject] if not self.get(field)]:
			labels = ", ".join(_(self.meta.get_label(field)) for field in missing)
			frappe.throw(_("Fill in before submitting: {0}").format(labels), title=_("Missing Values"))
		if not self.evidence:
			frappe.throw(_("Say where the numbers were read before submitting."), title=_("Missing Values"))
		self.submitted_on = now_datetime()

	def on_submit(self):
		locks.version_changed(self)

	def before_cancel(self):
		versions.refuse_if_used(self)

	def on_cancel(self):
		locks.version_changed(self)
