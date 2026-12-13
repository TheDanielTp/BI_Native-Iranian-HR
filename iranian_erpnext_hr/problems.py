"""Run a step that may fail and go on: for group orders and imports, which report everything that is wrong at once."""

from contextlib import contextmanager

import frappe
from frappe.utils import strip_html

REFUSED = (frappe.ValidationError, frappe.PermissionError, frappe.NameError)


@contextmanager
def own_messages():
	"""The messages inside do not reach the user."""
	outer, frappe.local.message_log = frappe.local.message_log, []
	try:
		yield
	finally:
		frappe.local.message_log = outer


def attempt(function):
	"""``(result, None)``, or ``(None, what is wrong)`` with everything undone that the function changed."""
	savepoint = "attempt_" + frappe.generate_hash(length=8)
	frappe.db.savepoint(savepoint)
	with own_messages():
		try:
			return function(), None
		except REFUSED as error:
			messages = [entry.get("message") for entry in frappe.local.message_log if entry.get("message")]
			frappe.db.rollback(save_point=savepoint)
			return None, strip_html(str((messages or [error])[-1] or type(error).__name__))
