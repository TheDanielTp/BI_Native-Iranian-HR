"""The steps of a Payroll Month: approve the inputs, calculate, approve, send back, close.

Every step checks the month as it is in the database, and either does all of its work or lists what is in the way."""

import frappe
from frappe import _
from frappe.utils import get_link_to_form, getdate, now_datetime
from frappe.utils.background_jobs import is_job_enqueued

from iranian_erpnext_hr.attendance import leave
from iranian_erpnext_hr.hrms_adapter import slips
from iranian_erpnext_hr.inputs import amounts, work
from iranian_erpnext_hr.payroll import calculation, differences, locks
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import terms
from iranian_erpnext_hr.posting import vouchers
from iranian_erpnext_hr.problems import attempt
from iranian_erpnext_hr.records import RECORD, review

IN_BACKGROUND_ABOVE = 30
INPUT_DOCUMENTS = {
	work.SUMMARY: "payroll_month",
	amounts.BATCH: "payroll_month",
	differences.RECALCULATION: "payment_month",
}


# ---- starting a step


def start(name, step, **arguments):
	"""Do a step now, or in the background for many people. Returns whether it is in the background."""
	month = frappe.get_doc(locks.MONTH, name)
	month.check_permission("write")
	if is_running(name):
		frappe.throw(_("{0} is being worked on. Wait until it is finished.").format(name))
	STEPS[step].check(month, **arguments)
	if step in IN_BACKGROUND and len(people_of(month)) > IN_BACKGROUND_ABOVE:
		frappe.enqueue(
			work_in_background,
			queue="long",
			timeout=3600,
			job_id=job_of(name),
			enqueue_after_commit=True,
			name=name,
			step=step,
			arguments=arguments,
		)
		return True
	do(name, step, arguments)
	return False


def do(name, step, arguments):
	month = frappe.get_doc(locks.MONTH, name, for_update=True)
	STEPS[step].check(month, **arguments)
	month.set("problems", [])
	with locks.own_action(name):
		STEPS[step].do(month, **arguments)
	locks.save(month)


def work_in_background(name, step, arguments):
	try:
		do(name, step, arguments)
	except Exception as error:
		frappe.db.rollback()
		frappe.log_error(title=f"Payroll month {name}: {step}")
		month = frappe.get_doc(locks.MONTH, name)
		month.set("problems", [{"message": frappe.utils.strip_html(str(error)) or type(error).__name__}])
		locks.save(month)
	frappe.db.commit()
	frappe.get_doc(locks.MONTH, name).notify_update()


def job_of(name):
	return f"payroll_month_{name}"


def is_running(name):
	return is_job_enqueued(job_of(name))


def people_of(month):
	return terms.people_of_month(month.company, month.jalali)


def check_status(month, *allowed):
	if month.status not in allowed:
		frappe.throw(_("This is not possible: {0} is {1}.").format(month.name, _(month.status)))


def check_approver():
	frappe.has_permission("Salary Slip", "submit", throw=True)


def note(month, action, reason=None):
	month.append(
		"steps",
		{"action": action, "user": frappe.session.user, "done_at": now_datetime(), "reason": reason},
	)


def problem(month, message, employee=None):
	month.append(
		"problems",
		{
			"employee": employee,
			"employee_name": employee and frappe.db.get_value("Employee", employee, "employee_name"),
			"message": message,
		},
	)


def other(month, direction):
	"""The month before or after this one, if it exists."""
	return locks.month_on(month.company, month.jalali.after(direction).start)


# ---- the steps


class ApproveInputs:
	"""Every person has work for every day, and no input is still a draft."""

	label = "Inputs approved"

	@staticmethod
	def check(month):
		check_status(month, locks.OPEN)

	@staticmethod
	def do(month):
		for doctype, field in INPUT_DOCUMENTS.items():
			for name in frappe.get_all(doctype, {field: month.name, "docstatus": 0}, pluck="name"):
				problem(month, _("{0} {1} is a draft. Submit or delete it.").format(_(doctype), name))
		for row in frappe.get_all(
			work.SUMMARY,
			{"payroll_month": month.name, "docstatus": 1, "outdated": 1},
			["name", "outdated_by"],
		):
			problem(
				month,
				_(
					"{0} changed after the work summary {1} was submitted. Amend it, or confirm that it is still correct."
				).format(row.outdated_by, row.name),
			)
		people = sorted(people_of(month))
		if not people:
			problem(month, _("No employee has to be paid for this month."))
		for employee in people:
			_result, message = attempt(lambda employee=employee: check_person(employee, month))
			if message:
				problem(month, message, employee)
		for employee, sites in strangers(month, people):
			problem(month, _("Is not employed in this month, but has work on {0}.").format(sites), employee)
		if month.problems:
			return
		month.status = locks.INPUTS_APPROVED
		locks.mark_outdated(month)
		note(month, ApproveInputs.label)
		why = vouchers.locked(month.company, month.end_date)
		if why:  # a warning only: the changer can still post it with a reason (design 15.4, I1)
			frappe.msgprint(
				_(
					"{0} The posting of this month will need a reason from the role that may change locked periods."
				).format(why),
				indicator="orange",
			)


def check_person(employee, month):
	"""The engine refuses days that do not add up; say it in the words of the work summary."""
	person, snapshot = calculation.snapshot_of(employee, month.name)
	worked = sum(entry.days for segment in snapshot.segments for entry in segment.work)
	if not worked:
		frappe.throw(_("{0} is in no Monthly Work Summary.").format(person.employee.employee_name))
	employed = sum(segment.days for segment in snapshot.segments)
	if worked != employed:
		frappe.throw(
			_("The work summaries have {0} days for {1}, who is employed on {2} days.").format(
				worked, person.employee.employee_name, employed
			)
		)
	calculation.check(snapshot)


def strangers(month, people):
	"""People in the work summaries whom the payroll does not pay."""
	found = {}
	for summary in frappe.get_all(
		work.SUMMARY, {"payroll_month": month.name, "docstatus": 1, "correction": 0}, ["name", "site"]
	):
		for employee in frappe.get_all(
			"Monthly Work Row", {"parent": summary.name, "days": (">", 0)}, pluck="employee", distinct=True
		):
			if employee not in people:
				found.setdefault(employee, []).append(summary.site)
	return [(employee, ", ".join(sites)) for employee, sites in found.items()]


class Calculate:
	"""A salary slip for everybody. Only what is missing or outdated is calculated, unless ``everybody`` is asked for."""

	label = "Calculated"

	@staticmethod
	def check(month, everybody=False):
		check_status(month, *locks.IN_WORK)
		before = other(month, -1)
		if before and before.status not in locks.PAID:
			frappe.throw(
				_("Approve {0} first: this month continues its balances.").format(
					get_link_to_form(locks.MONTH, before.name)
				)
			)

	@staticmethod
	def do(month, everybody=False):
		people = people_of(month)
		entry = slips.ensure_entry(month, people)
		existing = slips.drafts_of(month)
		for employee in set(existing) - people:
			slips.delete(existing.pop(employee).name)
		todo = sorted(
			employee
			for employee in people
			if everybody or employee not in existing or existing[employee].ir_outdated
		)
		for number, employee in enumerate(todo, 1):
			slip = existing.get(employee)
			_slip, message = attempt(
				lambda employee=employee, slip=slip: slips.calculate(month, entry, employee, slip)
			)
			if message:
				problem(month, message, employee)
			frappe.publish_progress(
				number * 100 / len(todo),
				title=_("Calculating"),
				doctype=month.doctype,
				docname=month.name,
			)
		set_totals(month)
		month.status = locks.INPUTS_APPROVED if month.problems else locks.CALCULATED
		note(month, Calculate.label)


def set_totals(month):
	month.update(slips.totals(month))


class Approve:
	"""Submit all slips, or none. From now on employees see them."""

	label = "Approved"

	@staticmethod
	def check(month):
		check_status(month, locks.CALCULATED)
		check_approver()
		last = next(row for row in reversed(month.steps) if row.action == Calculate.label)
		if last.user == frappe.session.user:
			frappe.throw(_("The month was calculated by you. Somebody else has to approve it."))

	@staticmethod
	def do(month):
		people, existing = people_of(month), slips.drafts_of(month)
		for employee in sorted(people ^ set(existing)):
			problem(month, _("The salary slip is missing or no longer needed. Calculate again."), employee)
		for employee, slip in sorted(existing.items()):
			if slip.ir_outdated:
				problem(month, _("Something changed after the calculation. Calculate again."), employee)
		if month.problems:
			return
		savepoint = "approve_month"
		frappe.db.savepoint(savepoint)
		leave.to_balance(month, lambda message, employee: problem(month, message, employee))
		if month.problems:
			frappe.db.rollback(save_point=savepoint)
			return
		for employee, slip in sorted(existing.items()):
			_result, message = attempt(lambda slip=slip: slips.submit(slip.name))
			if message:
				problem(month, message, employee)
		if month.problems:
			frappe.db.rollback(save_point=savepoint)
			for row in month.problems:
				locks.mark_outdated(month, row.employee)
			return
		slips.finish_entry(month)
		set_totals(month)
		month.status = locks.APPROVED
		note(month, Approve.label)


class SendBack:
	"""One step back, with a reason."""

	label = "Sent back"

	@staticmethod
	def check(month, reason=None):
		if month.status == locks.CLOSED:
			frappe.throw(_("A closed month never opens again. Use a Payroll Recalculation."))
		check_status(month, *locks.IN_WORK, locks.APPROVED)
		if not (reason or "").strip():
			frappe.throw(_("Enter the reason."))
		if month.status == locks.APPROVED:
			check_approver()
			after = other(month, 1)
			if after and after.status in locks.PAID:
				frappe.throw(
					_("{0} is {1} and continues the balances of this month. Send it back first.").format(
						get_link_to_form(locks.MONTH, after.name), _(after.status)
					)
				)

	@staticmethod
	def do(month, reason=None):
		if month.status == locks.APPROVED:
			leave.from_balance(month)
			slips.cancel_entry(month)
			if after := other(month, 1):
				locks.mark_outdated(after)
			# the new calculation takes the changes into account
			month.set("changes", [row for row in month.changes if row.recalculation])
			month.needs_recalculation = 0
			month.status = locks.INPUTS_APPROVED
			set_totals(month)
		else:
			month.status = locks.OPEN
		note(month, SendBack.label, reason)


class Close:
	label = "Closed"

	@staticmethod
	def check(month):
		check_approver()
		if month.status == locks.APPROVED and not month.is_trial:
			frappe.throw(_("Post the payroll and file the insurance and tax lists before closing the month."))
		check_status(month, locks.APPROVED if month.is_trial else locks.FILED)
		before = other(month, -1)
		if before and before.status != locks.CLOSED:
			frappe.throw(_("Close {0} first.").format(get_link_to_form(locks.MONTH, before.name)))

	@staticmethod
	def do(month):
		month.status = locks.CLOSED
		note(month, Close.label)


STEPS = {
	"approve_inputs": ApproveInputs,
	"calculate": Calculate,
	"approve": Approve,
	"send_back": SendBack,
	"close": Close,
}
IN_BACKGROUND = ("approve_inputs", "calculate", "approve", "send_back")


# ---- what the form shows


def checklist(month):
	"""``[{label, done, detail, doctype, filters}]``; ``done`` is ``None`` for what is not needed."""
	summaries = documents(work.SUMMARY, month, "site")
	submitted = {row.site for row in summaries if row.docstatus == 1}
	sites = {row.site for row in terms.orders_of_month(month.company, month.jalali)}
	missing = sorted(sites - submitted)
	outdated = [row.name for row in summaries if row.docstatus == 1 and row.outdated]
	rows = [
		{
			"label": _("Work summaries"),
			"done": not missing and not outdated and all(row.docstatus for row in summaries),
			"detail": "; ".join(
				[
					*([_("Missing: {0}").format(", ".join(missing))] if missing else []),
					*([_("Outdated: {0}").format(", ".join(outdated))] if outdated else []),
				]
			),
			"doctype": work.SUMMARY,
			"filters": {"payroll_month": month.name},
		}
	]
	for doctype, label, field in (
		(amounts.BATCH, _("Single amounts"), "payroll_month"),
		(differences.RECALCULATION, _("Differences of earlier months"), "payment_month"),
	):
		found = documents(doctype, month, field)
		drafts = [row.name for row in found if not row.docstatus]
		rows.append(
			{
				"label": label,
				"done": None if not found else not drafts,
				"detail": _("Drafts: {0}").format(", ".join(drafts)) if drafts else "",
				"doctype": doctype,
				"filters": {field: month.name},
			}
		)
	people, existing = len(people_of(month)), slips.drafts_of(month)
	made = len(existing) or month.number_of_slips
	outdated = sum(1 for slip in existing.values() if slip.ir_outdated)
	detail = _("{0} of {1}").format(made, people)
	if outdated:
		detail += ". " + _("{0} are outdated.").format(outdated)
	rows += [
		{
			"label": _("Salary slips"),
			"done": month.status in (locks.CALCULATED, *locks.PAID) and not outdated,
			"detail": detail,
			"doctype": "Salary Slip",
			"filters": {
				"company": month.company,
				"start_date": str(getdate(month.start_date)),
				"docstatus": ("!=", 2),
			},
		},
		looked_at(month),
		{"label": _("Approved by a second person"), "done": month.status in locks.PAID},
	]
	trial = month.is_trial
	for label, done in (
		(_("Posted to the ledger"), month.status in (locks.POSTED, *locks.FINAL)),
		(_("Insurance and tax lists filed"), month.status in locks.FINAL),
	):
		rows.append(
			{
				"label": label,
				"done": None if trial else done,
				"detail": _("Not needed: the month is a trial.") if trial else "",
			}
		)
	return rows


def looked_at(month):
	"""The marks of the variance report. They are a help for the approver and stop nothing."""
	checked, questioned, everybody = review.counts(month.name)
	return {
		"label": _("Slips checked one by one"),
		"done": checked == everybody if checked or questioned else None,
		"detail": _("Checked: {0} of {1}. Questioned: {2}.").format(checked, everybody, questioned)
		if checked or questioned
		else "",
		"doctype": RECORD,
		"filters": {"payroll_month": month.name, "status": ("!=", "Superseded")},
	}


def documents(doctype, month, field):
	filters = {"docstatus": ("<", 2)}
	filters[INPUT_DOCUMENTS[doctype]] = month.name
	if doctype == work.SUMMARY:
		filters["correction"] = 0
	return frappe.get_all(
		doctype, filters, ["name", "docstatus", field, *(["outdated"] if doctype == work.SUMMARY else [])]
	)


def next_month(month):
	"""Open the month after this one."""
	following = PayrollMonth(*month.jalali).after(1)
	return frappe.get_doc({"doctype": locks.MONTH, "company": month.company, **as_fields(following)}).insert()


def as_fields(month):
	options = frappe.get_meta(locks.MONTH).get_field("month").options.split("\n")
	return {"year": month.year, "month": [name for name in options if name][month.month - 1]}
