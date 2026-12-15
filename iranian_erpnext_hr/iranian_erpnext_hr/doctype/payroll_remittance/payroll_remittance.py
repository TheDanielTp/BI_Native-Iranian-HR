"""Paying on what payroll withheld or owes to others: the social security organization, the tax office, the payees of
deduction plans (design 9.4).

The rows are the calculation lines of a posted month that were not paid on yet. Each is debited to the account the
posting credited, so the liability is cleared where it was made.
"""

import frappe
from frappe import _
from frappe.model.document import Document

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.filing import state
from iranian_erpnext_hr.posting import accounts as a
from iranian_erpnext_hr.posting import month as posting
from iranian_erpnext_hr.posting import owed as o
from iranian_erpnext_hr.posting import vouchers as v

SSO, TAX, PAYEE = "Social Security", "Tax Office", "Payee of Deductions"
EMPLOYEE_SIDE = ("Deduction",)


class PayrollRemittance(Document):
	def onload(self):
		# rahparvaz refuses this date without a reason from the role that may change locked periods (design 15.4, I1)
		self.set_onload("locked", v.locked(self.company, self.payment_date))

	def validate(self):
		self.check_account()
		if not o.is_posted(self.payroll_month):
			frappe.throw(_("{0} is not posted yet.").format(self.payroll_month))
		self.collect()

	def check_account(self):
		account = frappe.get_cached_value(
			"Account", self.paid_from, ["company", "account_type"], as_dict=True
		)
		if not account or account.company != self.company or account.account_type not in ("Bank", "Cash"):
			frappe.throw(_("{0} is not a bank or cash account of {1}.").format(self.paid_from, self.company))

	# ---- what is paid

	def wanted(self, line, resolver):
		if self.payee_kind == SSO:
			return line.rule in (m.INSURANCE_EMPLOYEE, m.INSURANCE_EMPLOYER, m.INSURANCE_UNEMPLOYMENT) and (
				line.workshop == self.workshop
			)
		if self.payee_kind == TAX:
			return line.rule == m.TAX
		return (
			line.rule in (a.PLAN_DEDUCTION, a.PLAN_EMPLOYER)
			and resolver.plan(line.reference).payee == self.payee
		)

	def collect(self):
		resolver = a.Accounts(self.company)
		done = self.remitted()
		rows = []
		for record in posting.records(self.payroll_month, posted_settlements=True):
			for line in record.lines:
				if not self.wanted(line, resolver):
					continue
				key = (record.employee, line.salary_component, line.reference or "")
				amount = int(line.amount) - done.get(key, 0)
				if amount <= 0:
					continue
				employee_share = amount if line.side in EMPLOYEE_SIDE else 0
				rows.append(
					{
						"employee": record.employee,
						"employee_name": record.employee_name,
						"payroll_month": self.payroll_month,
						"salary_component": line.salary_component,
						"site": line.site or record.site,
						"employee_share": employee_share,
						"employer_share": amount - employee_share,
						"amount": amount,
						"reference": line.reference,
					}
				)
		self.set("rows", rows)
		self.total_employee = sum(row["employee_share"] for row in rows)
		self.total_employer = sum(row["employer_share"] for row in rows)
		self.total = self.total_employee + self.total_employer

	def remitted(self):
		"""{(employee, pay item, reference): amount} paid on by other submitted remittances of the month."""
		row = frappe.qb.DocType("Payroll Remittance Row")
		parent = frappe.qb.DocType("Payroll Remittance")
		found = (
			frappe.qb.from_(row)
			.join(parent)
			.on(parent.name == row.parent)
			.select(row.employee, row.salary_component, row.reference, row.amount)
			.where((parent.docstatus == 1) & (row.payroll_month == self.payroll_month))
			.where(parent.name != (self.name or ""))
		).run(as_dict=True)
		totals = {}
		for entry in found:
			key = (entry.employee, entry.salary_component, entry.reference or "")
			totals[key] = totals.get(key, 0) + int(entry.amount)
		return totals

	# ---- submit and cancel

	def before_submit(self):
		self.collect()
		if not self.rows:
			frappe.throw(_("Nothing is left to pay for {0}.").format(self.payroll_month))
		vouchers, problems = self.build()
		if problems:
			frappe.throw("<br>".join(problems), title=_("The Remittance Cannot Be Posted"))
		names = v.journal_entries(self, vouchers, self.payment_date, self.remark())
		self.set(
			"vouchers",
			[
				{"journal_entry": name, "number_of_rows": len(rows), "total": sum(row.debit for row in rows)}
				for name, rows in zip(names, vouchers, strict=True)
			],
		)

	def remark(self):
		payee = {SSO: self.workshop, TAX: _(TAX), PAYEE: self.payee}[self.payee_kind]
		return _("Paid to {0} for {1}: {2}").format(payee, self.payroll_month, self.name)

	def build(self):
		resolver = a.Accounts(self.company)
		tafsili = v.Tafsili(self.company)
		people = []
		for row in self.rows:
			line = frappe._dict(
				side="Deduction" if row.employee_share else "Employer",
				salary_component=row.salary_component,
				amount=row.amount,
				rule=self.rule_of(row, resolver),
				reference=row.reference,
			)
			credit = [target for target, _debit, owed in resolver.sides(line, row.site, row.employee) if owed]
			if not credit:
				continue
			person = v.Rows()
			layers, problem = tafsili.values(credit[0], row.employee)
			if problem:
				resolver.problem(f"{row.employee}: {problem}")
			person.add(credit[0], row.amount, 0, layers=layers, what=row.salary_component)
			person.add(a.Target(self.paid_from), 0, row.amount, what=_("Paid"))
			people.append(person)
		if resolver.problems:
			return [], list(resolver.problems)
		return [list(rows.lines()) for rows in v.group(people)], []

	def rule_of(self, row, resolver):
		if self.payee_kind == TAX:
			return m.TAX
		if self.payee_kind == PAYEE:
			return a.PLAN_DEDUCTION if row.employee_share else a.PLAN_EMPLOYER
		return m.INSURANCE_EMPLOYEE if row.employee_share else m.INSURANCE_EMPLOYER

	def on_submit(self):
		state.refresh_paid(self.payroll_month)

	def before_cancel(self):
		v.refuse_locked_cancel(self, [row.journal_entry for row in self.vouchers])

	def on_cancel(self):
		v.cancel([row.journal_entry for row in self.vouchers], self)
		state.refresh_paid(self.payroll_month)
