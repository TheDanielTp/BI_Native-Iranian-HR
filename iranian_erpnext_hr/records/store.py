"""Writing a Payroll Calculation Record. A salary slip has one draft record, which becomes active when the slip is submitted. It is
kept as superseded when the slip is cancelled."""

import json

import frappe

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.calculate import VERSION
from iranian_erpnext_hr.engine.result import DEDUCTION, EARNING, EMPLOYER, Result
from iranian_erpnext_hr.records import ACTIVE, CARRIED, DRAFT, RECORD, SUPERSEDED, review
from iranian_erpnext_hr.snapshot import messages


def keep(calculation, source, status=DRAFT):
	"""``source`` is ``{"salary_slip": name}``, ``{"settlement": name}`` or ``{"recalculation": name}``."""
	snapshot, result = calculation.snapshot, calculation.result
	draft = source.get("salary_slip") or source.get("settlement")
	name = draft and frappe.db.get_value(RECORD, {**source, "status": DRAFT})
	doc = frappe.get_doc(RECORD, name) if name else frappe.new_doc(RECORD)
	result_before = doc.result
	doc.update(
		{
			**source,
			"employee": calculation.employee,
			"employee_name": frappe.db.get_value("Employee", calculation.employee, "employee_name"),
			"company": frappe.db.get_value("Payroll Month", calculation.payroll_month, "company"),
			"payroll_month": calculation.payroll_month,
			"status": status,
			"site": calculation.home,
			"total_earnings": result.total(EARNING),
			"total_deductions": result.total(DEDUCTION),
			"net_pay": result.net,
			"total_employer": result.total(EMPLOYER),
			"engine_version": VERSION,
			"policy": calculation.policy,
			"parameter_sets": "\n".join(calculation.parameter_sets),
			"notes": "\n".join([*calculation.notes, *(messages.text(*note) for note in result.notes)]),
			"snapshot": json.dumps(snapshot.to_dict(), ensure_ascii=False, indent=1),
			"result": json.dumps(result.to_dict(), ensure_ascii=False, indent=1),
		}
	)
	doc.set("lines", list(_lines(snapshot, result)))
	review.after_calculation(doc, result_before)
	# made by the system; nobody has the right to write one
	doc.flags.ignore_permissions = True
	doc.flags.ignore_links = True  # every linked record was just read
	doc.save()
	return doc.name


def _lines(snapshot, result):
	for line in result.lines:
		yield {
			"side": line.side.title(),
			"salary_component": line.item,
			"amount": line.amount,
			"rule": line.rule,
			"site": line.site,
			"workshop": line.workshop,
			"belongs_to": "{}-{:02}".format(*line.month) if line.month else None,
			"insurable": line.insurable,
			"taxable": line.taxable,
			"reference": line.inputs.get("reference") or line.inputs.get("source"),
		}
	items = {entry.reference: entry.item for entry in snapshot.deductions}
	for reference, amount in result.carried.items():
		yield {
			"side": CARRIED,
			"salary_component": items[reference],
			"amount": amount,
			"reference": reference,
		}


def activate(slip):
	frappe.db.set_value(RECORD, {"salary_slip": slip, "status": DRAFT}, "status", ACTIVE)


def supersede(slip):
	"""The slip was cancelled or deleted. A draft that was never approved is not kept."""
	for name in frappe.get_all(RECORD, {"salary_slip": slip, "status": DRAFT}, pluck="name"):
		frappe.delete_doc(RECORD, name, ignore_permissions=True, force=True)
	frappe.db.set_value(RECORD, {"salary_slip": slip, "status": ACTIVE}, "status", SUPERSEDED)


def read(name):
	"""``(Snapshot, Result)`` of a record."""
	snapshot, result = frappe.db.get_value(RECORD, name, ["snapshot", "result"])
	return m.Snapshot.from_dict(json.loads(snapshot)), Result.from_dict(json.loads(result))
