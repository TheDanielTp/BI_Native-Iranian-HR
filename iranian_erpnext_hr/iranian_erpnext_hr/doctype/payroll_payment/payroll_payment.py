"""Payment of wages, advances and on-account pay (design 9.3).

Wages are paid in any number of parts, and nobody is paid more than is owed. An advance or an on-account payment has no
slip yet: it goes to the advances account and is deducted again, with a deduction plan, from the month it names.
"""

import math

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_link_to_form, getdate

from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.personnel import terms
from iranian_erpnext_hr.posting import accounts as a
from iranian_erpnext_hr.posting import owed as o
from iranian_erpnext_hr.posting import vouchers as v

WAGES, ADVANCE, ON_ACCOUNT, SETTLEMENT = "Wages", "Advance", "On Account", "Settlement"
OWED = (WAGES, SETTLEMENT)  # paid from what a posting made owed
ALL, PERCENT, EACH, LIMIT, BY_HAND = (
	"All Owed",
	"A Percentage",
	"An Amount per Person",
	"Up to a Limit per Person",
	"By Hand",
)


class PayrollPayment(Document):
	def onload(self):
		# rahparvaz refuses this date without a reason from the role that may change locked periods (design 15.4, I1)
		self.set_onload("locked", v.locked(self.company, self.payment_date))

	# ---- filling in

	@frappe.whitelist()
	def list_people(self):
		"""Rows for everybody: what is owed for wages, everybody employed in the month for an advance."""
		self.check_permission("write")
		month = frappe.get_doc(locks.MONTH, self.payroll_month)
		settlements = {}
		if self.kind == WAGES:
			found = o.owed(self.company, self.payroll_month, leave_out=self.name)
			people = [
				(employee, row.owed) for (employee, _month), row in sorted(found.items()) if row.owed > 0
			]
		elif self.kind == SETTLEMENT:
			found = o.settlements_owed(self.company, self.payroll_month, leave_out=self.name)
			people = [
				(employee, row.owed) for (employee, _name), row in sorted(found.items()) if row.owed > 0
			]
			settlements = {employee: name for (employee, name), row in found.items() if row.owed > 0}
		else:
			people = [
				(employee, None) for employee in sorted(terms.people_of_month(self.company, month.jalali))
			]
		self.set("rows", [])
		for employee, owed in people:
			amount = self.share(owed)
			if amount:
				self.append(
					"rows",
					{
						"employee": employee,
						"payroll_month": self.payroll_month,
						"owed": owed,
						"amount": amount,
						"employee_settlement": settlements.get(employee),
					},
				)
		self.save()

	def share(self, owed):
		if self.method == ALL:
			return owed or 0
		if self.method == PERCENT:
			return math.floor((owed or 0) * flt(self.percent) / 100)
		if self.method == EACH:
			return int(self.amount or 0) if owed is None else min(int(self.amount or 0), owed)
		if self.method == LIMIT:
			return min(int(self.amount or 0), owed if owed is not None else int(self.amount or 0))
		return owed or 0

	# ---- checks

	def validate(self):
		self.check_account()
		if self.kind == ON_ACCOUNT:
			self.recovery_months = 1
		self.recovery_months = max(int(self.recovery_months or 1), 1)
		seen = set()
		owed = {}
		if self.kind == WAGES:
			owed = o.owed(self.company, leave_out=self.name)
		elif self.kind == SETTLEMENT:
			owed = o.settlements_owed(self.company, leave_out=self.name)
		for row in self.rows:
			row.payroll_month = row.payroll_month or self.payroll_month
			if self.kind == SETTLEMENT and not row.employee_settlement:
				row.employee_settlement = frappe.db.get_value(
					"Employee Settlement",
					{"employee": row.employee, "docstatus": 1, "payroll_month": row.payroll_month},
				)
			key = (row.employee, row.employee_settlement if self.kind == SETTLEMENT else row.payroll_month)
			if key in seen:
				frappe.throw(
					_("Row {0}: {1} is listed twice for {2}.").format(
						row.idx, row.employee, row.payroll_month
					)
				)
			seen.add(key)
			row.amount = int(row.amount or 0)
			if row.amount <= 0:
				frappe.throw(
					_("Row {0}: the amount must be a whole number of rials above zero.").format(row.idx)
				)
			if self.kind in OWED:
				row.owed = owed[key].owed if key in owed else 0
				if row.amount > row.owed:
					frappe.throw(
						_("Row {0}: {1} is owed {2} for {3}; {4} is more.").format(
							row.idx,
							row.employee_name or row.employee,
							row.owed,
							row.payroll_month,
							row.amount,
						)
					)
			self.mark_sheba(row)
		self.total = sum(row.amount for row in self.rows)
		self.number_of_people = len({row.employee for row in self.rows})
		if self.kind not in OWED:
			locks.check_open(self.payroll_month, _(self.kind))

	def check_account(self):
		account = frappe.get_cached_value(
			"Account", self.paid_from, ["company", "account_type", "is_group"], as_dict=True
		)
		if not account or account.company != self.company or account.is_group:
			frappe.throw(_("{0} is not an account of {1}.").format(self.paid_from, self.company))
		if account.account_type not in ("Bank", "Cash"):
			frappe.throw(_("{0} is not a bank or cash account.").format(self.paid_from))

	def mark_sheba(self, row):
		"""Whether the Sheba changed since the person was last paid, and by whom."""
		row.iban = frappe.db.get_value("Employee", row.employee, "iban")
		last = frappe.db.sql(
			"""select max(payment.modified) from `tabPayroll Payment Row` row
			join `tabPayroll Payment` payment on payment.name = row.parent
			where row.employee = %s and payment.docstatus = 1 and payment.name != %s""",
			(row.employee, self.name or ""),
		)[0][0]
		filters = {"ref_doctype": "Employee", "docname": row.employee, "data": ("like", '%"iban"%')}
		if last:
			filters["creation"] = (">", last)
		change = frappe.get_all("Version", filters, ["owner"], order_by="creation desc", limit=1)
		row.sheba_changed = int(bool(change))
		row.sheba_changed_by = change[0].owner if change else None

	# ---- submit

	def before_submit(self):
		if not self.rows:
			frappe.throw(_("Nobody is paid."))
		for row in self.rows:
			if row.sheba_changed and row.sheba_changed_by == frappe.session.user:
				frappe.throw(
					_(
						"Row {0}: you changed the Sheba of {1}. Somebody else has to submit this payment."
					).format(row.idx, row.employee_name or row.employee)
				)
		vouchers, problems = self.build()
		if problems:
			frappe.throw("<br>".join(problems), title=_("The Payment Cannot Be Posted"))
		names = v.journal_entries(self, vouchers, self.payment_date, self.remark())
		self.set(
			"vouchers",
			[
				{"journal_entry": name, "number_of_rows": len(rows), "total": sum(row.debit for row in rows)}
				for name, rows in zip(names, vouchers, strict=True)
			],
		)
		if self.kind not in OWED:
			self.make_plans()

	def remark(self):
		return _("{0} of {1}: {2}").format(_(self.kind), self.payroll_month, self.name)

	def build(self, rows=None, reverse=False):
		"""([voucher rows], problems): the owed or advanced side for each person, the bank for the whole voucher."""
		resolver = a.Accounts(self.company)
		tafsili = v.Tafsili(self.company)
		sites = {}
		if self.kind == WAGES:
			sites = o.net_pay(self.company)
		elif self.kind == SETTLEMENT:
			sites = o.settlements_owed(self.company)
		people = []
		for row in rows or self.rows:
			key = (row.employee, row.employee_settlement if self.kind == SETTLEMENT else row.payroll_month)
			site = sites[key].site if self.kind in OWED else self.site_of(row)
			if self.kind in OWED:
				target = resolver.wages(site, row.employee)
			else:
				target = resolver.find(site, a.CREDIT, a.ADVANCES)
				target = target and resolver.with_party(target, "Employee", row.employee)
			if not target:
				continue
			person = v.Rows()
			layers, problem = tafsili.values(target, row.employee)
			if problem:
				resolver.problem(f"{row.employee}: {problem}")
			debit, credit = (0, row.amount) if reverse else (row.amount, 0)
			person.add(target, debit, credit, layers=layers, what=row.employee_name or row.employee)
			person.add(a.Target(self.paid_from), credit, debit, what=_("Paid"))
			people.append(person)
		if resolver.problems:
			return [], list(resolver.problems)
		return [list(rows.lines()) for rows in v.group(people)], []

	def site_of(self, row):
		return frappe.db.get_value("Employee", row.employee, "ir_site") or frappe.db.get_value(
			"Payroll Company Settings", self.company, "default_site"
		)

	def make_plans(self):
		kind = frappe.db.get_value("Payroll Company Settings", self.company, "advance_type")
		if not kind or frappe.db.get_value("Payroll Deduction Type", kind, "kind") != "Advance":
			frappe.throw(
				_(
					"Choose a deduction type of the kind Advance for advances in the payroll settings of {0} first."
				).format(self.company)
			)
		start = frappe.db.get_value(locks.MONTH, self.payroll_month, "start_date")
		for row in self.rows:
			plan = frappe.get_doc(
				{
					"doctype": "Payroll Deduction Plan",
					"employee": row.employee,
					"deduction_type": kind,
					"from_date": start,
					"amount": math.ceil(row.amount / self.recovery_months),
					"total": row.amount,
					"note": _("{0} {1}").format(_(self.kind), self.name),
				}
			)
			plan.flags.ignore_permissions = True
			plan.insert()
			plan.submit()
			row.plan = plan.name

	@frappe.whitelist()
	def bank_list(self) -> None:
		"""A plain Excel list for the bank: Sheba, amount, name. Each bank's own format is made from it."""
		from frappe.utils.xlsxutils import make_xlsx

		self.check_permission("read")
		rows = [[_("Sheba"), _("Amount"), _("Employee Name"), _("Employee"), _("Payroll Month")]]
		rows += [
			[row.iban, row.amount, row.employee_name, row.employee, row.payroll_month]
			for row in self.rows
			if not row.returned
		]
		frappe.response["filename"] = f"{self.name}.xlsx"
		frappe.response["filecontent"] = make_xlsx(rows, self.name[:31]).getvalue()
		frappe.response["type"] = "binary"

	# ---- cancel and returns

	def before_cancel(self):
		v.refuse_locked_cancel(
			self, [*[row.journal_entry for row in self.vouchers], *[row.return_voucher for row in self.rows]]
		)
		for row in self.rows:
			if row.plan and frappe.db.get_value("Payroll Deduction Plan", row.plan, "docstatus") == 1:
				plan = frappe.get_doc("Payroll Deduction Plan", row.plan)
				plan.flags.ignore_permissions = True
				plan.cancel()

	def on_cancel(self):
		returns = [row.return_voucher for row in self.rows if row.return_voucher]
		v.cancel([*[row.journal_entry for row in self.vouchers], *returns], self)

	@frappe.whitelist()
	def return_rows(self, rows: list):
		"""Transfers that came back: they are owed again."""
		self.check_permission("submit")
		if self.docstatus != 1 or self.kind not in OWED:
			frappe.throw(_("Only a submitted payment of wages or settlements has returns."))
		returned = [row for row in self.rows if row.name in rows and not row.returned]
		if not returned:
			return
		vouchers, problems = self.build(returned, reverse=True)
		if problems:
			frappe.throw("<br>".join(problems))
		if len(vouchers) > 1:
			frappe.throw(_("Enter at most {0} returns at once.").format(v.MAX_ROWS // 2))
		names = v.journal_entries(self, vouchers, getdate(), _("Returned: {0}").format(self.name))
		for row in returned:
			row.db_set({"returned": 1, "return_voucher": names[0]})
		frappe.msgprint(_("{0} returned. They are owed again.").format(len(returned)), alert=True)
		return get_link_to_form("Journal Entry", names[0])
