import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, get_link_to_form, getdate

from iranian_erpnext_hr.hrms_adapter.switch import is_enabled
from iranian_erpnext_hr.payroll import locks, month, run
from iranian_erpnext_hr.posting import vouchers
from iranian_erpnext_hr.records import review

POSTED_OR_LATER = (locks.POSTED, locks.FILED, locks.CLOSED)


class PayrollMonth(Document):
	"""One company's payroll of one Jalali month. The status decides what may still change; only the steps in ``payroll.run``
	move it."""

	@property
	def jalali(self):
		options = [name for name in self.meta.get_field("month").options.split("\n") if name]
		return month.PayrollMonth(cint(self.year), options.index(self.month) + 1)

	@property
	def is_trial(self):
		"""Beside another payroll system: nothing is posted or filed."""
		live_from = frappe.get_cached_value("Payroll Company Settings", self.company, "live_from")
		return not live_from or getdate(self.start_date) < getdate(live_from)

	def autoname(self):
		self.name = f"{frappe.get_cached_value('Company', self.company, 'abbr')}-{self.jalali}"

	def before_insert(self):
		if not is_enabled(self.company):
			frappe.throw(_("{0} does not use Iranian payroll.").format(self.company))
		self.update(
			{
				"status": locks.OPEN,
				"start_date": self.jalali.start,
				"end_date": self.jalali.end,
				"needs_recalculation": 0,
			}
		)
		for table in ("steps", "problems", "changes"):
			self.set(table, [])
		last = frappe.get_all(
			self.doctype, {"company": self.company}, ["name", "end_date"], order_by="end_date desc", limit=1
		)
		if last and month.PayrollMonth.of(last[0].end_date).after(1) != self.jalali:
			frappe.throw(
				_("The months follow each other: the last one of {0} is {1}.").format(
					self.company, get_link_to_form(self.doctype, last[0].name)
				)
			)

	def validate(self):
		if not self.is_new() and not self.flags.own_action:
			frappe.throw(_("A Payroll Month is changed with its buttons only."))

	def on_trash(self):
		if self.status != locks.OPEN or run.other(self, 1):
			frappe.throw(_("Only the last month can be deleted, and only while it is open."))
		for doctype, field in run.INPUT_DOCUMENTS.items():
			if name := frappe.db.get_value(doctype, {field: self.name, "docstatus": ("<", 2)}):
				frappe.throw(_("{0} {1} belongs to this month.").format(_(doctype), name))
		if frappe.db.exists(
			"Salary Slip", {"company": self.company, "start_date": self.start_date, "docstatus": 0}
		):
			frappe.throw(_("The month has salary slips already."))


@frappe.whitelist()
def get_checklist(name: str) -> dict:
	doc = frappe.get_doc(locks.MONTH, name)
	doc.check_permission("read")
	later = locks.months_since(doc.company, doc.jalali.after(1).start)
	return {
		"rows": run.checklist(doc),
		"running": run.is_running(name),
		"questioned": review.counts(name)[1],
		"trial": doc.is_trial,
		"is_last": not later,
		"payment_month": next((row.name for row in later if row.status == locks.OPEN), None),
		# accounting has locked the month end: its posting needs a reason from the role that may change it (15.4, I1)
		"locked": vouchers.locked(doc.company, doc.end_date) if doc.status not in POSTED_OR_LATER else None,
	}


@frappe.whitelist(methods=["POST"])
def approve_inputs(name: str) -> bool:
	return run.start(name, "approve_inputs")


@frappe.whitelist(methods=["POST"])
def calculate(name: str, everybody: bool = False) -> bool:
	return run.start(name, "calculate", everybody=everybody)


@frappe.whitelist(methods=["POST"])
def approve(name: str) -> bool:
	return run.start(name, "approve")


@frappe.whitelist(methods=["POST"])
def send_back(name: str, reason: str) -> bool:
	return run.start(name, "send_back", reason=reason)


@frappe.whitelist(methods=["POST"])
def close(name: str) -> bool:
	return run.start(name, "close")


@frappe.whitelist(methods=["POST"])
def open_next(name: str) -> str:
	doc = frappe.get_doc(locks.MONTH, name)
	doc.check_permission("read")
	return run.next_month(doc).name
