import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html, getdate

from iranian_erpnext_hr.engine.rounding import to_rial
from iranian_erpnext_hr.iranian_erpnext_hr.doctype.job_group_wage.job_group_wage import wage_of
from iranian_erpnext_hr.iranian_erpnext_hr.doctype.personnel_order.personnel_order import copy_terms
from iranian_erpnext_hr.payroll.month import PayrollMonth, months_later
from iranian_erpnext_hr.personnel import (
	FEES,
	HIRE,
	HOURLY,
	LABOUR_SUPPLY,
	NO_TERMS,
	SENIORITY_STEP,
	YEARLY_RAISE,
	appraisal,
	approval,
	names,
	periods,
	terms,
)
from iranian_erpnext_hr.personnel.order_run import LegalNumbers, anniversaries, raised, raised_wage
from iranian_erpnext_hr.problems import attempt
from iranian_erpnext_hr.snapshot import versions

BY_PERCENTAGE = "Raised by the Percentage"
NO_WAGE = (*FEES, LABOUR_SUPPLY)
IN_BACKGROUND_ABOVE = 50


class PersonnelOrderRun(Document):
	"""Orders of one kind for many people. It proposes them, the user corrects the rows, and submitting makes all of them or none."""

	def validate(self):
		names.check_company(self, "site", "department", "new_site", "new_department")
		if self.purpose != YEARLY_RAISE:
			self.appraisal_cycle = None
		appraisal.check(self)
		if self.purpose == SENIORITY_STEP:
			self.validate_period()
		elif not self.effective_from:
			frappe.throw(_("Enter {0}.").format(_(self.meta.get_label("effective_from"))))
		employees = [row.employee for row in self.rows]
		if len(set(employees)) != len(employees):
			frappe.throw(_("An employee is listed twice."))
		for row in self.rows:
			self.validate_row(row)
		self.number_of_orders = len(self.rows)

	def validate_period(self):
		periods.check_order(self, _("Service Anniversaries"))
		if not self.from_date or not self.to_date:
			frappe.throw(_("Enter the first and the last day of the service anniversaries."))
		if getdate(self.to_date) > months_later(self.from_date, 12):
			frappe.throw(_("Choose at most one year, so that nobody gets two steps in one run."))

	def validate_row(self, row):
		if frappe.db.get_value("Employee", row.employee, "company") != self.company:
			frappe.throw(_("Row {0}: {1} is of another company.").format(row.idx, row.employee))
		if self.purpose != SENIORITY_STEP:
			row.effective_from = self.effective_from
		elif not getdate(self.from_date) <= getdate(row.effective_from) <= getdate(self.to_date):
			frappe.throw(_("Row {0}: the date is outside the period.").format(row.idx))
		present = terms.order_on(row.employee, getdate(row.effective_from))
		if not present or present.name != row.previous_order:
			frappe.throw(
				_("Row {0}: the order of {1} has changed. List the employees again.").format(
					row.idx, row.employee_name
				)
			)

	# ---- the proposal

	@frappe.whitelist()
	def get_employees(self) -> None:
		self.check_permission("write" if self.name and not self.is_new() else "create")
		if self.docstatus:
			return
		if not self.company or not self.purpose:
			frappe.throw(_("Choose the company and the purpose first."))
		if self.purpose == SENIORITY_STEP:
			self.validate_period()
			proposals = self.propose_steps()
		else:
			if not self.effective_from:
				frappe.throw(_("Enter {0}.").format(_(self.meta.get_label("effective_from"))))
			proposals = self.propose_raises() if self.purpose == YEARLY_RAISE else self.propose_transfers()
		self.set("rows", [])
		for proposal in sorted(proposals, key=lambda row: row["employee"]):
			self.append("rows", proposal)
		self.number_of_orders = len(self.rows)
		if not self.rows:
			frappe.msgprint(_("Nobody matches."))

	def present(self, day):
		"""The order in force on a day and its contract, for everybody whom the filters leave."""
		for name in terms.in_force(self.company, day).values():
			if pair := self.fitting(name, day):
				yield pair

	def fitting(self, name, day):
		order = frappe.get_doc(terms.ORDER, name)
		contract = terms.contract_on(order.employee, day) or frappe.get_cached_doc(
			terms.CONTRACT, order.contract
		)
		if (
			(not self.site or order.site == self.site)
			and (not self.department or order.department == self.department)
			and (not self.contract_kind or contract.kind == self.contract_kind)
		):
			return order, contract

	def row_of(self, order, day, **values):
		return {
			"employee": order.employee,
			"employee_name": order.employee_name,
			"effective_from": day,
			"previous_order": order.name,
			"old_wage": order.wage,
			"new_wage": order.wage,
			"old_seniority": order.seniority,
			"new_seniority": order.seniority,
			**values,
		}

	def propose_raises(self):
		day = getdate(self.effective_from)
		legal = LegalNumbers(day)
		if not self.raise_rate and not self.raise_per_day:
			self.raise_rate, self.raise_per_day = legal.raise_rate, legal.raise_per_day
		if not self.seniority_in_raise or not self.items_in_raise:
			frappe.throw(_("Choose first whether the seniority base and the other items are raised."))
		self.from_parameters = legal.name
		rate = versions.percent(self.raise_rate)
		appraisal.check(self)
		results = self.appraisal_cycle and appraisal.Results(
			self.company, self.appraisal_cycle, self.appraisal_scale
		)
		for order, contract in self.present(day):
			if contract.kind in NO_WAGE:
				continue
			if getdate(order.effective_from) == day and order.kind in (HIRE, YEARLY_RAISE):
				continue  # already on the terms of this year
			share, hours = self.basis(order.employee, contract, day)
			notes = self.outdated_allowances(order, legal)
			wage, added = wage_of(self.company, order.job_group, day), 0
			if results:
				row, note = results.of(order.employee)
				added = versions.percent(row.raise_rate) if row else 0
				notes.append(note)
				if added and wage:
					notes.append(
						_("The wage is that of the job group, without a percentage for the appraisal")
					)
			wage = wage or raised_wage(
				int(order.wage), rate + added, int(self.raise_per_day or 0), legal.minimum, share, hours
			)
			seniority = order.seniority
			if self.seniority_in_raise == BY_PERCENTAGE:
				seniority = raised(order.seniority, rate)
			yield self.row_of(
				order,
				day,
				new_wage=wage,
				new_seniority=seniority,
				note=", ".join(notes),
			)

	def basis(self, employee, contract, day):
		"""The contracted share of a day, and for an hourly contract how many hours a day has."""
		hard_job = terms.hard_job_on(frappe.get_cached_doc("Employee", employee), day)
		share = terms.contracted_share(contract, hard_job)
		return share, self.policy(day).hours_in_day if contract.kind == HOURLY else None

	def policy(self, day):
		return versions.policy(
			frappe.get_cached_doc(
				versions.POLICY, versions.policy_of(self.company, PayrollMonth.of(getdate(day)))
			)
		)

	def outdated_allowances(self, order, legal):
		"""Allowances in the order that the new approved amount overtakes. The new order leaves them out, so the approved amount
		is paid."""
		rules = {entry.item: entry.rule for entry in self.policy(self.effective_from).items}
		return [
			row.salary_component
			for row in order.items
			if row.amount < legal.allowances.get(rules.get(row.salary_component), 0)
		]

	def propose_steps(self):
		first, last = getdate(self.from_date), getdate(self.to_date)
		for employee in set(
			frappe.get_all(
				terms.ORDER,
				{"company": self.company, "docstatus": 1, "effective_from": ("<=", last)},
				pluck="employee",
			)
		):
			for day in anniversaries(terms.hired_on(employee, last), first, last):
				present = terms.order_on(employee, day)
				pair = present and present.kind not in NO_TERMS and self.fitting(present.name, day)
				if pair and pair[1].kind not in NO_WAGE and not self.has_step(employee, day):
					yield self.step(*pair, day)

	def has_step(self, employee, day):
		return frappe.db.exists(
			terms.ORDER, {"employee": employee, "docstatus": 1, "kind": SENIORITY_STEP, "effective_from": day}
		)

	def step(self, order, contract, day):
		share, _hours = self.basis(order.employee, contract, day)
		added = to_rial(LegalNumbers(day).seniority(order.job_group) * share)
		return self.row_of(order, day, new_seniority=int(order.seniority or 0) + added)

	def propose_transfers(self):
		if not self.new_site:
			frappe.throw(_("Enter {0}.").format(_(self.meta.get_label("new_site"))))
		for order, _contract in self.present(getdate(self.effective_from)):
			if order.site != self.new_site or order.department != (self.new_department or order.department):
				yield self.row_of(
					order,
					self.effective_from,
					new_site=self.new_site,
					new_department=self.new_department or order.department,
				)

	# ---- the orders

	def submit(self):
		if len(self.rows) <= IN_BACKGROUND_ABOVE:
			return self._submit()
		self.check_permission("submit")
		# the background job reads the document from the database
		self.docstatus = 0
		self.save()
		self.run_in_background("submit")

	def cancel(self):
		if len(self.rows) <= IN_BACKGROUND_ABOVE:
			return self._cancel()
		self.check_permission("cancel")
		self.run_in_background("cancel")

	def run_in_background(self, action):
		frappe.msgprint(
			_(
				"{0} orders are processed in the background. If something is wrong, nothing is changed and the reason is added here as a comment."
			).format(len(self.rows)),
			alert=True,
		)
		self.queue_action(action, timeout=3600)

	def before_submit(self):
		approval.check_bulk(self)
		if not self.rows:
			frappe.throw(_("There are no orders to make. List the employees first."))

	def on_submit(self):
		wrong = []
		for row in self.rows:
			order, problem = attempt(lambda row=row: self.make_order(row).insert().submit())
			if problem:
				wrong.append(f"{escape_html(row.employee_name)}: {escape_html(problem)}")
			else:
				row.db_set("new_order", order.name)
		if wrong:
			frappe.throw("<br>".join(wrong), title=_("No Order Was Made"))

	def make_order(self, row):
		previous = frappe.get_doc(terms.ORDER, row.previous_order)
		contract = terms.contract_on(row.employee, getdate(row.effective_from))
		order = frappe.new_doc(terms.ORDER)
		order.flags.made_in_bulk = True  # the run itself was approved by a second person
		copy_terms(order, previous)
		order.update(
			{
				"employee": row.employee,
				"kind": self.purpose,
				"issued_on": self.issued_on,
				"effective_from": row.effective_from,
				"contract": contract.name if contract else previous.contract,
				"wage": row.new_wage,
				"seniority": row.new_seniority,
				"order_run": self.name,
			}
		)
		if row.new_site:
			order.update({"site": row.new_site, "department": row.new_department, "staff_category": None})
		if self.purpose == YEARLY_RAISE:
			self.raise_items(order)
		return order

	def raise_items(self, order):
		outdated = self.outdated_allowances(order, LegalNumbers(self.effective_from))
		order.items = [row for row in order.items if row.salary_component not in outdated]
		if self.items_in_raise == BY_PERCENTAGE:
			fixed = {entry.item for entry in self.policy(self.effective_from).items if entry.in_fixed_wage}
			for row in order.items:
				if row.salary_component in fixed:
					row.amount = raised(row.amount, versions.percent(self.raise_rate))

	def on_cancel(self):
		for row in reversed(self.rows):
			if row.new_order and frappe.db.get_value(terms.ORDER, row.new_order, "docstatus") == 1:
				frappe.get_doc(terms.ORDER, row.new_order).cancel()
