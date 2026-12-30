from datetime import timedelta

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now_datetime
from rahparvaz.localization.calendar import format_jalali

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.calculate import gross
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.hrms_adapter import structure
from iranian_erpnext_hr.hrms_adapter.switch import is_enabled
from iranian_erpnext_hr.iranian_erpnext_hr.doctype.job_group_wage.job_group_wage import wage_of
from iranian_erpnext_hr.payroll import locks
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import (
	END,
	FEES,
	HIRE,
	LABOUR_SUPPLY,
	NO_TERMS,
	RETURN,
	SUSPENSION,
	approval,
	discipline,
	names,
	terms,
)
from iranian_erpnext_hr.problems import attempt
from iranian_erpnext_hr.snapshot import choices, messages, person, versions

IN_ORDERS = (m.GIVEN, m.MISSION, *m.ALLOWANCES)
PAY = ("wage", "seniority")
POST = ("site", "department", "designation", "grade", "job_group", "staff_category")


class PersonnelOrder(Document):
	"""The only source of pay terms. It is in force from its date until the next order."""

	def validate(self):
		self.company = frappe.db.get_value("Employee", self.employee, "company")
		if self.kind in NO_TERMS:
			self.clear_terms()
		if self.kind == SUSPENSION and not (self.reason or "").strip():
			frappe.throw(_("Enter the reason of the suspension."))
		names.check_company(self, "contract", "site", "department")
		self.validate_dates()
		self.validate_contract()
		self.validate_amounts()
		self.set_previous()
		if self.kind not in NO_TERMS:
			self.validate_site()
			self.set_wage_of_group()
			self.compare_pay()
		if self.kind == RETURN and self.docstatus == 0:
			self.name_missed_runs()
		approval.track(self)

	def clear_terms(self):
		for field in (*PAY, *POST, "monthly_pay", "previous_monthly_pay", "pay_difference"):
			self.set(field, None)
		self.items, self.monthly_items = [], []
		if self.kind == END and self.last_day:
			self.effective_from = getdate(self.last_day) + timedelta(days=1)

	def validate_dates(self):
		if not self.effective_from:
			label = "last_day" if self.kind == END else "effective_from"
			frappe.throw(_("Enter {0}.").format(_(self.meta.get_label(label))))
		if self.kind != END:
			self.last_day = self.end_reason = self.dismissal_opinion = None
		joined = frappe.db.get_value("Employee", self.employee, "date_of_joining")
		if getdate(self.effective_from) < getdate(joined):
			frappe.throw(
				_("The order applies before {0}, the date of joining.").format(format_jalali(joined))
			)

	def validate_contract(self):
		contract = frappe.get_doc("Employment Contract", self.contract)
		if contract.employee != self.employee or contract.docstatus == 2:
			frappe.throw(_("{0} is not a valid contract of this employee.").format(self.contract))
		day = getdate(self.last_day or self.effective_from)
		last = min(getdate(contract.to_date or terms.NEVER), getdate(contract.ended_on or terms.NEVER))
		if not getdate(contract.from_date) <= day <= last:
			frappe.throw(_("{0} is outside the contract {1}.").format(format_jalali(day), self.contract))
		if (
			self.kind not in NO_TERMS
			and contract.kind in (*FEES, LABOUR_SUPPLY)
			and (self.wage or self.seniority)
		):
			frappe.throw(_("A contract of the kind {0} has no wage.").format(_(contract.kind)))
		if contract.kind == LABOUR_SUPPLY and self.items:
			frappe.throw(_("Supplied workers are paid by their own employer, so the order has no pay items."))

	def validate_amounts(self):
		for label, amount in (
			*((_(self.meta.get_label(field)), self.get(field) or 0) for field in PAY),
			*((row.salary_component, row.amount) for row in self.items),
		):
			if amount < 0 or amount != int(amount):
				frappe.throw(_("{0} must be a whole number of rials.").format(label))

	def validate_site(self):
		if not self.site:
			frappe.throw(_("Enter {0}.").format(_(self.meta.get_label("site"))))
		site = frappe.get_cached_doc("Payroll Site", self.site)
		if not site.is_open(getdate(self.effective_from)):
			frappe.throw(_("{0} is closed on {1}.").format(self.site, format_jalali(self.effective_from)))
		self.staff_category = self.staff_category or site.staff_category

	# ---- the order before this one

	def set_previous(self):
		orders = terms.orders_of(self.employee)
		day = getdate(self.effective_from)
		before = [row for row in orders if row.effective_from <= day]
		later = [row for row in orders if row.effective_from > day]
		terms.check_sequence([*before, frappe._dict(kind=self.kind, effective_from=day), *later])
		previous_order = before[-1].name if before else None
		if self.docstatus == 1 and self.previous_order != previous_order:
			frappe.throw(
				_("{0} was submitted after this draft was made. Save the draft again and check it.").format(
					previous_order or self.previous_order
				)
			)
		self.previous_order = previous_order
		previous = frappe._dict()
		# a Return is compared with the order before the suspension
		with_terms = next((row.name for row in reversed(before) if row.kind not in NO_TERMS), None)
		if with_terms and self.kind != HIRE:
			previous = frappe.db.get_value(self.doctype, with_terms, PAY, as_dict=True)
		self.previous_wage, self.previous_seniority = previous.wage, previous.seniority

	def set_wage_of_group(self):
		"""With a job-classification plan the wage is the one of the job group, or more."""
		wage = wage_of(self.company, self.job_group, self.effective_from)
		if wage and not self.wage:
			self.wage = wage
		elif wage and self.wage < wage:
			frappe.throw(
				_("The wage is below {0}, the wage of the job group {1}.").format(f"{wage:,}", self.job_group)
			)

	def name_missed_runs(self):
		"""A group order run leaves out whoever is suspended on its date, so the Return has to carry what it gave."""
		suspended = terms.order_on(self.employee, getdate(self.effective_from) - timedelta(days=1))
		if not suspended or suspended.kind != SUSPENSION:
			return
		runs = frappe.get_all(
			"Personnel Order Run",
			{
				"company": self.company,
				"docstatus": 1,
				"effective_from": ("between", (suspended.effective_from, self.effective_from)),
			},
			pluck="name",
		)
		if runs:
			frappe.msgprint(
				_(
					"These group orders were made while the person was suspended and left them out: {0}. Give what they gave in this order."
				).format(", ".join(runs)),
				indicator="orange",
			)

	# ---- what it pays

	def compare_pay(self):
		"""A whole month under this order and under the one before it. A draft is saved even if it cannot be calculated yet."""
		day = getdate(self.effective_from)
		month = PayrollMonth.of(day)
		self.monthly_pay = self.previous_monthly_pay = self.pay_difference = 0
		pay, problem = attempt(lambda: monthly_pay(self.employee, day, draft=self))
		self.set(
			"monthly_items",
			[
				{"salary_component": item, "unit": "Per Month", "amount": amount}
				for item, amount in (pay or {}).items()
			],
		)
		self.monthly_pay = sum((pay or {}).values())
		if problem and self.docstatus == 0:
			frappe.msgprint(
				_("The order can be saved, but not submitted yet: {0}").format(problem), indicator="orange"
			)
		if self.kind not in (HIRE, RETURN):
			before, _problem = attempt(
				lambda: monthly_pay(self.employee, day - timedelta(days=1), month=month)
			)
			self.previous_monthly_pay = sum((before or {}).values())
		if self.monthly_pay and self.previous_monthly_pay:
			self.pay_difference = self.monthly_pay - self.previous_monthly_pay

	def before_submit(self):
		approval.check(self)
		if frappe.db.get_value("Employment Contract", self.contract, "docstatus") != 1:
			frappe.throw(_("Submit the contract {0} first.").format(self.contract))
		if self.kind not in NO_TERMS:
			monthly_pay(self.employee, getdate(self.effective_from), draft=self)
		if self.kind == END:
			discipline.check_dismissal(self)
		self.submitted_on = now_datetime()

	def on_submit(self):
		if self.kind == END:
			frappe.db.set_value("Employment Contract", self.contract, "ended_on", self.last_day)
			frappe.db.set_value("Employee", self.employee, "relieving_date", self.last_day)
		elif self.kind != SUSPENSION and is_enabled(self.company):
			structure.assign(self.employee, self.effective_from)
		terms.sync_employee(self.employee)
		self.name_later_orders()
		locks.order_changed(self)

	def name_later_orders(self):
		later = [
			row.name
			for row in terms.orders_of(self.employee)
			if getdate(row.effective_from) > getdate(self.effective_from)
		]
		if later:
			frappe.msgprint(
				_("These orders apply after this one and keep their own amounts: {0}").format(
					", ".join(later)
				),
				indicator="orange",
			)

	def before_cancel(self):
		terms.check_sequence([row for row in terms.orders_of(self.employee) if row.name != self.name])
		versions.refuse_if_used(self)
		approval.cancelled(self)
		# the row of a group order keeps the name of the order it made
		self.ignore_linked_doctypes = ("Personnel Order Run",)

	def on_cancel(self):
		if self.kind == END:
			frappe.db.set_value("Employment Contract", self.contract, "ended_on", None)
			frappe.db.set_value("Employee", self.employee, "relieving_date", None)
		terms.sync_employee(self.employee)
		locks.order_changed(self)


def monthly_pay(employee, day, draft=None, month=None):
	"""The fixed pay of a whole month: pay item -> amount. Hourly pay depends on the hours, so the order is only checked."""
	try:
		snapshot = person.whole_month(employee, day, draft, month)
		if not snapshot:
			return {}
		pay = gross(snapshot)
		return {} if snapshot.segments[0].contract == m.HOURLY else pay
	except CalculationError as error:
		messages.throw(error)


def copy_terms(order, source):
	"""Take over the post and the pay of another order."""
	for field in (*POST, *PAY):
		order.set(field, source.get(field))
	order.set(
		"items",
		[
			{"salary_component": row.salary_component, "unit": row.unit, "amount": row.amount}
			for row in source.items
		],
	)


@frappe.whitelist()
def present_terms(employee: str, day: str | None = None) -> dict:
	"""The contract and the terms in force, as a start for the next order."""
	frappe.has_permission("Personnel Order", "create", throw=True)
	frappe.get_doc("Employee", employee).check_permission("read")
	day = getdate(day)
	order, contract = terms.order_on(employee, day), terms.contract_on(employee, day)
	result = frappe.new_doc("Personnel Order")
	suspended = bool(order and order.kind == SUSPENSION)
	if suspended:  # a Return starts from the terms before the suspension
		order = next(
			(row for row in reversed(terms.orders_of(employee, day)) if row.kind not in NO_TERMS), None
		)
	if order and order.kind != END:
		source = frappe.get_doc("Personnel Order", order.name)
		source.check_permission("read")
		copy_terms(result, source)
	elif contract:
		result.update(
			frappe.db.get_value(
				"Employment Contract",
				contract.name,
				["site", "department", "designation", "staff_category"],
				as_dict=True,
			)
		)
	return {
		**{field: result.get(field) for field in (*POST, *PAY)},
		"items": [
			{"salary_component": row.salary_component, "unit": row.unit, "amount": row.amount}
			for row in result.items
		],
		"contract": contract.name if contract else None,
		"employed": bool(order and order.kind != END),
		"suspended": suspended,
	}


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def order_items(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict
) -> list[list[str]]:
	"""The pay items of the policy that an order can contain. Without a company or a policy there are none: a link search
	logs every error it raises, so it says nothing, and the form says why (``missing_policy``)."""
	frappe.has_permission("Personnel Order", "create", throw=True)
	if not filters.get("company"):
		return []
	policy = versions.find_policy(filters["company"], PayrollMonth.of(getdate(filters.get("day"))))
	if not policy:
		return []
	return frappe.get_all(
		"Payroll Policy Item",
		{
			"parent": policy,
			"rule": ("in", [label for label, rule in choices.RULES.items() if rule in IN_ORDERS]),
			"salary_component": ("like", f"%{txt}%"),
		},
		["salary_component", "rule"],
		order_by="idx",
		limit_start=start,
		limit_page_length=page_len,
		as_list=True,
	)


@frappe.whitelist()
def missing_policy(company: str, day: str | None = None) -> str | None:
	"""Why the pay items of an order cannot be chosen, or None."""
	frappe.has_permission("Personnel Order", "create", throw=True)
	month = PayrollMonth.of(getdate(day))
	if versions.find_policy(company, month):
		return None
	return _(
		"{0} has no submitted Payroll Policy for {1}, so no pay item can be added to the order. Submit a Payroll Policy first."
	).format(company, format_jalali(month.start))
