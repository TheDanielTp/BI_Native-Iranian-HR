import math

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import get_datetime, now_datetime

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.calculation import jalali
from iranian_erpnext_hr.payroll.compare import PAY, RECOVER, compare
from iranian_erpnext_hr.payroll.differences import by_year
from iranian_erpnext_hr.personnel import names, terms
from iranian_erpnext_hr.problems import attempt
from iranian_erpnext_hr.records import ACTIVE, DRAFT, RECORD, SUPERSEDED, store

SETTINGS = "Payroll Company Settings"
IN_BACKGROUND_ABOVE = 50


class PayrollRecalculation(Document):
	"""Months that can no longer change, calculated again with what is known today. The differences become inputs of an open month."""

	def validate(self):
		names.check_company(self, "payment_month")
		locks.check_open(self.payment_month, _("The recalculation"))
		if (self.recovery_months or 0) < 1:
			frappe.throw(_("An overpaid amount is recovered in at least one month."))
		self.check_scope()
		if self.docstatus == 0 and not self.flags.calculated and self.scope_changed():
			self.clear_result()

	def check_scope(self):
		months = [row.payroll_month for row in self.months]
		if len(set(months)) != len(months) or len(self.chosen()) != len(self.employees):
			frappe.throw(_("A month or an employee is listed twice."))
		payment = frappe.db.get_value(locks.MONTH, self.payment_month, "start_date")
		for name in months:
			month = frappe.db.get_value(locks.MONTH, name, ["company", "status", "start_date"], as_dict=True)
			if month.company != self.company:
				frappe.throw(_("{0} is a month of another company.").format(name))
			if month.status not in locks.FINAL or month.start_date >= payment:
				frappe.throw(
					_(
						"{0} is {1}. Only a filed or closed month before the payment is calculated again; others are sent back."
					).format(name, _(month.status))
				)
		for row in self.employees:
			if frappe.db.get_value("Employee", row.employee, "company") != self.company:
				frappe.throw(_("Row {0}: {1} is of another company.").format(row.idx, row.employee))

	def chosen(self):
		return {row.employee for row in self.employees}

	def scope_changed(self):
		before = self.get_doc_before_save()
		return not before or any(
			[row.get(field) for row in before.get(table)] != [row.get(field) for row in self.get(table)]
			for table, field in (("months", "payroll_month"), ("employees", "employee"))
		)

	def clear_result(self):
		for table in ("people", "rows", "problems"):
			self.set(table, [])
		self.total_to_pay = self.total_to_recover = 0
		self.calculated_on = None

	# ---- calculating

	def people_of(self, payroll_month):
		"""Whom to calculate: the chosen people, or those whose records changed since the month was paid."""
		if self.employees:
			return self.chosen()
		people = set()
		for row in frappe.get_doc(locks.MONTH, payroll_month).changes:
			if row.recalculation:
				continue
			if row.employee:
				people.add(row.employee)
				continue
			people |= terms.people_of_month(self.company, jalali(payroll_month))
			people.update(
				frappe.get_all(RECORD, {"payroll_month": payroll_month, "status": ACTIVE}, pluck="employee")
			)
		return people

	@frappe.whitelist(methods=["POST"])
	def calculate(self) -> bool:
		"""Returns whether it is done in the background."""
		doc = frappe.get_doc(self.doctype, self.name)
		doc.check_permission("write")
		if doc.docstatus:
			frappe.throw(_("{0} is submitted already.").format(self.name))
		if sum(len(doc.people_of(row.payroll_month)) for row in doc.months) > IN_BACKGROUND_ABOVE:
			frappe.enqueue_doc(
				doc.doctype, doc.name, "calculate_now", queue="long", timeout=3600, enqueue_after_commit=True
			)
			return True
		doc.calculate_now()
		return False

	def calculate_now(self):
		self.clear_result()
		self.delete_records()
		staff = terms.people_of_month(self.company, jalali(self.payment_month))
		for payroll_month in sorted(
			(row.payroll_month for row in self.months), key=lambda name: jalali(name)
		):
			for employee in sorted(self.people_of(payroll_month)):
				_result, problem = attempt(
					lambda employee=employee, payroll_month=payroll_month: self.add(
						employee, payroll_month, staff
					)
				)
				if problem:
					self.append(
						"problems",
						{"employee": employee, "message": f"{payroll_month}: {problem}"},
					)
		self.total_to_pay = sum(row.difference for row in self.people if row.treatment == PAY)
		self.total_to_recover = sum(row.to_recover for row in self.people)
		self.calculated_on = now_datetime()
		self.flags.calculated = True
		self.save()
		self.notify_update()

	def add(self, employee, payroll_month, staff):
		self.refuse_unpaid(employee, payroll_month)
		found = compare(employee, payroll_month)
		if not found:
			return
		if employee not in staff:
			frappe.throw(
				_("The person has left, so {0} cannot be paid or deducted with a salary slip.").format(
					f"{found.amount:,}"
				)
			)
		if found.treatment == RECOVER and found.calculation.snapshot.policy.overpayment == m.REFUSE:
			frappe.throw(
				_(
					"{0} was overpaid by {1}. The payroll policy of that month leaves an overpayment to be settled by "
					"hand."
				).format(payroll_month, f"{found.amount:,}")
			)
		earlier, payment = jalali(payroll_month), jalali(self.payment_month)
		if (
			found.treatment == PAY
			and by_year(found.calculation.snapshot)
			and earlier.year != payment.year
			and any(
				row.employee == employee
				and row.treatment == PAY
				and jalali(row.payroll_month).year == earlier.year
				for row in self.people
			)
		):
			frappe.throw(
				_(
					"The tax year {0} is taxed as a whole. Pay the difference of this month in another month."
				).format(earlier.year)
			)
		record = store.keep(found.calculation, {"recalculation": self.name})
		self.append(
			"people",
			{
				"employee": employee,
				"payroll_month": payroll_month,
				"difference": found.amount,
				"treatment": found.treatment,
				"to_recover": found.to_recover,
				"record": record,
			},
		)
		for (item, site, workshop), entry in found.items.items():
			self.append(
				"rows",
				{
					"employee": employee,
					"payroll_month": payroll_month,
					"salary_component": item,
					"site": site,
					"workshop": workshop,
					"before": entry.before,
					"now": entry.now,
					"amount": entry.amount,
					"insurable": entry.insurable,
					"taxable": entry.taxable,
				},
			)

	def refuse_unpaid(self, employee, payroll_month):
		"""A second difference starts from what the first one paid, so the first one has to be paid before."""
		for parent in frappe.get_all(
			"Payroll Recalculation Person",
			{"employee": employee, "payroll_month": payroll_month, "treatment": PAY, "docstatus": 1},
			pluck="parent",
		):
			month = frappe.db.get_value(self.doctype, parent, "payment_month")
			if frappe.db.get_value(locks.MONTH, month, "status") not in locks.PAID:
				frappe.throw(_("The difference of {0} is not paid yet.").format(parent))

	def delete_records(self):
		for name in frappe.get_all(RECORD, {"recalculation": self.name, "status": DRAFT}, pluck="name"):
			frappe.delete_doc(RECORD, name, ignore_permissions=True, force=True)

	# ---- submitting

	def before_submit(self):
		if not self.calculated_on:
			frappe.throw(_("Calculate first."))
		for row in self.months:
			newest = max(
				(
					get_datetime(change.changed_on)
					for change in frappe.get_doc(locks.MONTH, row.payroll_month).changes
				),
				default=None,
			)
			if newest and newest > get_datetime(self.calculated_on):
				frappe.throw(
					_("{0} changed after the calculation. Calculate again.").format(row.payroll_month)
				)
		self.refuse_overtaken()

	def refuse_overtaken(self):
		"""Another recalculation was submitted or cancelled meanwhile: this one would pay its difference a second time."""
		for row in self.people:
			if frappe.db.exists(
				RECORD,
				{
					"employee": row.employee,
					"payroll_month": row.payroll_month,
					"recalculation": ("not in", ("", self.name)),
					"status": ("in", (ACTIVE, SUPERSEDED)),
					"modified": (">", self.calculated_on),
				},
			):
				frappe.throw(
					_("{0} changed after the calculation. Calculate again.").format(row.payroll_month)
				)

	def on_submit(self):
		self.make_plans()
		frappe.db.set_value(RECORD, {"recalculation": self.name, "status": DRAFT}, "status", ACTIVE)
		self.settle_changes()

	def make_plans(self):
		"""One plan for each person, for all overpaid months together."""
		amounts = {}
		for row in self.people:
			if row.treatment == RECOVER and row.to_recover:
				amounts.setdefault(row.employee, []).append(row)
		if not amounts:
			return
		kind = frappe.db.get_value(SETTINGS, self.company, "overpayment_type")
		if not kind:
			frappe.throw(
				_(
					"Choose the deduction type for overpaid wages in the payroll settings of {0} first."
				).format(self.company)
			)
		for employee, rows in amounts.items():
			total = int(sum(row.to_recover for row in rows))
			plan = frappe.get_doc(
				{
					"doctype": "Payroll Deduction Plan",
					"employee": employee,
					"deduction_type": kind,
					"from_date": jalali(self.payment_month).start,
					"amount": math.ceil(total / self.recovery_months),
					"total": total,
					"recalculation": self.name,
				}
			).insert()
			plan.submit()
			for row in rows:
				row.db_set("plan", plan.name)

	def settle_changes(self):
		"""The months no longer need a recalculation for the people who were calculated without a problem."""
		failed = {row.employee for row in self.problems}
		for row in self.months:
			month, people = frappe.get_doc(locks.MONTH, row.payroll_month), self.people_of(row.payroll_month)
			for change in month.changes:
				if change.recalculation:
					continue
				if change.employee:
					done = change.employee in people - failed
				else:  # everybody
					done = not self.employees and not failed
				if done:
					change.recalculation = self.name
			self.save_month(month)

	def save_month(self, month):
		month.needs_recalculation = int(any(not change.recalculation for change in month.changes))
		locks.save(month)

	def before_cancel(self):
		locks.check_open(self.payment_month, _("The recalculation"))
		for person in self.people:
			newer = frappe.get_all(
				"Payroll Recalculation Person",
				{
					"employee": person.employee,
					"payroll_month": person.payroll_month,
					"docstatus": 1,
					"parent": ("!=", self.name),
					"creation": (">", person.creation),
				},
				pluck="parent",
			)
			if newer:
				frappe.throw(_("{0} continues this recalculation. Cancel it first.").format(newer[0]))
		for plan in {row.plan for row in self.people if row.plan}:
			frappe.get_doc("Payroll Deduction Plan", plan).cancel()

	def on_cancel(self):
		frappe.db.set_value(RECORD, {"recalculation": self.name, "status": ACTIVE}, "status", SUPERSEDED)
		for row in self.months:
			month = frappe.get_doc(locks.MONTH, row.payroll_month)
			for change in month.changes:
				if change.recalculation == self.name:
					change.recalculation = None
			self.save_month(month)

	def on_trash(self):
		self.delete_records()
