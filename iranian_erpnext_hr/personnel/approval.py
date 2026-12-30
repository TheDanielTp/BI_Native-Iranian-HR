"""Two people approve a personnel order: HR checks it, then payroll submits it (design 15.4, P7).

The steps and their roles are a Frappe Workflow, which an administrator may change. A site has one workflow for a doctype, so
each company says in its settings whether it uses the second step. Frappe lets whoever may submit a document skip its workflow
with a plain submit, so the rule itself is kept here.
"""

import frappe
from frappe import _
from frappe.model.workflow import (
	get_workflow,
	get_workflow_name,
	is_transition_condition_satisfied,
	set_workflow_state_on_action,
)
from frappe.utils import cint, now_datetime

from iranian_erpnext_hr.personnel import terms

TWO_STEPS = "HR, then Payroll"
WORKFLOW, FIELD = "Personnel Order Approval", "approval_state"
DRAFT, CHECKED, APPROVED, CANCELLED = "Draft", "Checked by HR", "Approved", "Cancelled"
SEND, BACK, APPROVE = "Send to Payroll", "Send Back", "Approve"
COMPANY_SAYS = 'frappe.db.get_value("Payroll Company Settings", doc.company, "order_approval")'
# what HR checked: payroll approves exactly this, or sends the order back
CONTENT = (
	"employee kind contract effective_from last_day end_reason dismissal_opinion reason issued_on site department designation "
	"grade job_group staff_category"
).split()


def two_steps(company):
	return frappe.get_cached_value("Payroll Company Settings", company, "order_approval") == TWO_STEPS


def ensure_workflow():
	"""The ready-made steps, unless the site already has a workflow for personnel orders."""
	if get_workflow_name(terms.ORDER):
		return
	if frappe.db.exists("Workflow", WORKFLOW):  # an administrator switched it off
		frappe.throw(
			_("The workflow {0} is not active. An administrator has to activate it first.").format(
				_(WORKFLOW)
			)
		)
	for state, style in ((DRAFT, ""), (CHECKED, "Warning"), (APPROVED, "Success"), (CANCELLED, "Danger")):
		add_missing("Workflow State", "workflow_state_name", state, style=style)
	for action in (SEND, BACK, APPROVE):
		add_missing("Workflow Action Master", "workflow_action_name", action)
	# whoever may submit an order keeps that where one step is enough, also a role the company made itself
	submitters = sorted({row.role for row in frappe.get_meta(terms.ORDER).permissions if row.submit})
	one, two = f'{COMPANY_SAYS} != "{TWO_STEPS}"', f'{COMPANY_SAYS} == "{TWO_STEPS}"'
	frappe.get_doc(
		{
			"doctype": "Workflow",
			"workflow_name": WORKFLOW,
			"document_type": terms.ORDER,
			"workflow_state_field": FIELD,
			"is_active": 1,
			"send_email_alert": 0,
			"states": [
				{"state": state, "doc_status": status, "allow_edit": role, "send_email": 0}
				for state, status, role in (
					(DRAFT, "0", "All"),  # the permissions of the document still decide
					(CHECKED, "0", "Administrator"),  # nobody edits what was checked
					(APPROVED, "1", "All"),
					(CANCELLED, "2", "All"),
				)
			],
			"transitions": [
				{"state": state, "action": action, "next_state": to, "allowed": role, "condition": condition}
				for state, action, to, role, condition in (
					*((DRAFT, APPROVE, APPROVED, role, one) for role in submitters),
					(DRAFT, SEND, CHECKED, "HR Manager", two),
					(CHECKED, APPROVE, APPROVED, "Payroll Manager", None),
					(CHECKED, BACK, DRAFT, "Payroll Manager", None),
					(CHECKED, BACK, DRAFT, "HR Manager", None),
				)
			],
		}
	).insert(ignore_permissions=True)


def add_missing(doctype, field, name, **values):
	if not frappe.db.exists(doctype, name):
		frappe.get_doc({"doctype": doctype, field: name, **values}).insert(ignore_permissions=True)


def track(doc):
	"""On every save: who took the order past the first state. What was checked is not changed afterwards."""
	before = doc.get_doc_before_save()
	if doc.docstatus.is_submitted() and before and before.docstatus.is_submitted():
		return
	if not two_steps(doc.company) or doc.flags.made_in_bulk:
		return
	if not get_workflow_name(terms.ORDER):
		return  # without the steps nobody can check or approve; the submit says so
	workflow = get_workflow(terms.ORDER)
	first, field = workflow.states[0].state, workflow.workflow_state_field
	state, stored = doc.get(field) or first, (before and before.get(field)) or first
	doc.checked_by, doc.checked_on = (before.checked_by, before.checked_on) if before else (None, None)
	if state == first and stored != first and not doc.docstatus.is_submitted():
		doc.checked_by = doc.checked_on = None
	elif stored == first and state != first:
		doc.checked_by, doc.checked_on = frappe.session.user, now_datetime()
	elif doc.checked_by and changed(doc, before):
		frappe.throw(_("The order was checked by HR. Send it back before you change it."))


def changed(doc, before):
	def content(order):
		rows = [(row.salary_component, row.unit, cint(row.amount)) for row in order.get("items") or []]
		return (
			[str(order.get(field) or "") for field in CONTENT],
			cint(order.wage),
			cint(order.seniority),
			rows,
		)

	return content(doc) != content(before)


def check(doc):
	"""Before an order is submitted, however that is asked for."""
	if not two_steps(doc.company) or doc.flags.made_in_bulk:
		return
	stored = doc.get_doc_before_save()
	if not stored or not stored.checked_by:
		frappe.throw(_("HR has to check this order first: choose Send to Payroll in the menu Actions."))
	if stored.checked_by == frappe.session.user:
		frappe.throw(_("You checked this order. Somebody else has to approve it."))
	if not may_finish(stored):
		frappe.throw(_("The approval of this order is not yours."), frappe.PermissionError)


def may_finish(doc):
	"""Whether the workflow lets the user submit the document from its state, or from any state after the first."""
	if not get_workflow_name(terms.ORDER):
		frappe.throw(
			_("Personnel orders of {0} need two steps, but no Workflow of Personnel Order is active.").format(
				doc.company
			)
		)
	workflow = get_workflow(terms.ORDER)
	final = {row.state for row in workflow.states if cint(row.doc_status) == 1}
	state = doc.get(workflow.workflow_state_field)
	return any(
		row.next_state in final
		and (row.state == state if state else row.state != workflow.states[0].state)
		and row.allowed in frappe.get_roles()
		and is_transition_condition_satisfied(row, doc)
		for row in workflow.transitions
	)


def cancelled(doc):
	"""Frappe leaves the state as it was when a document is cancelled without a step of the workflow."""
	if name := get_workflow_name(terms.ORDER):
		set_workflow_state_on_action(doc, name, "cancel")


def check_bulk(doc):
	"""A group order or an import makes many orders at once: the second person is whoever submits it."""
	if not two_steps(doc.company):
		return
	if doc.owner == frappe.session.user:
		frappe.throw(
			_("Orders of {0} need two people. Somebody else has to do this step.").format(doc.company)
		)
	if not may_finish(doc):
		frappe.throw(_("The approval of these orders is not yours."), frappe.PermissionError)
