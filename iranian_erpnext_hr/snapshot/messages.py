"""The engine's messages and explanations in the language of the user."""

import frappe
from frappe import _

from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.engine.explain import explain
from iranian_erpnext_hr.snapshot import choices


def text(message, *values):
	"""A message of the engine, translated. The names of switches and rules become the words on the policy form."""
	return _(message).format(*(_name(value) for value in values))


def _name(value):
	if value in choices.QUESTIONS:
		return _(frappe.get_meta("Payroll Policy").get_label(value))
	for label, rule in choices.RULES.items():
		if value == rule:
			return _(label)
	# amounts get separators; years, months and days stay as they are
	return f"{value:,}" if type(value) is int and abs(value) >= 10_000 else value


def throw(error: CalculationError, title=None):
	frappe.throw(text(error.message, *error.values), title=title or _("Payroll Calculation"))


def explanation(line):
	return explain(line, _)
