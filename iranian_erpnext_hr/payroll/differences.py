"""Differences of earlier months, as the submitted Payroll Recalculations left them for the month that pays them."""

from fractions import Fraction

import frappe

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine.insurance import limits
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.records import history, store

RECALCULATION = "Payroll Recalculation"


def of_month(employee, payroll_month, month):
	"""The snapshot fields ``differences``, ``earlier_insurance`` and ``earlier_tax``."""
	differences, insurance, tax = [], [], []
	for name in frappe.get_all(
		RECALCULATION, {"payment_month": payroll_month, "docstatus": 1}, order_by="name", pluck="name"
	):
		doc = frappe.get_cached_doc(RECALCULATION, name)
		for person in doc.people:
			if person.employee != employee or person.treatment != "Pay":
				continue
			earlier = PayrollMonth.of(
				frappe.get_cached_value("Payroll Month", person.payroll_month, "start_date")
			)
			rows = [
				m.Difference(
					*earlier,
					corrects=row.salary_component,
					site=row.site,
					workshop=row.workshop,
					amount=int(row.amount),
					insurable=int(row.insurable),
					taxable=int(row.taxable),
				)
				for row in doc.rows
				if row.employee == employee and row.payroll_month == person.payroll_month
			]
			differences += rows
			snapshot, result = store.read(person.record)
			insurance += _insured(employee, earlier, month, snapshot, {row.workshop for row in rows})
			taxable, paid, months = history.settled_tax(employee, earlier, month, by_year(snapshot))
			tax.append(
				m.EarlierTax(
					*earlier,
					taxable=taxable,
					tax=paid,
					# somebody who had no slip in that month has a whole new one
					months=Fraction(result.tax_months) if months is None else months,
					parameters=snapshot.tax_parameters,
					status=snapshot.tax_status,
					reliefs=snapshot.tax_reliefs,
					brackets=snapshot.policy.part_month_brackets or m.ALL_BRACKETS,
					reduction_other_employer=snapshot.policy.reduction_other_employer,
				)
			)
	return {
		"differences": tuple(differences),
		"earlier_insurance": tuple(insurance),
		"earlier_tax": tuple(tax),
	}


def by_year(snapshot):
	return snapshot.policy.tax_method == m.YEAR_TO_DATE and snapshot.tax_status == m.MAIN_EMPLOYER


def _insured(employee, earlier, month, snapshot, workshops):
	"""How each workshop insured the month, with the floor and the ceiling that should have applied."""
	allowed = limits(snapshot)
	insured = [segment for segment in snapshot.segments if segment.insurance_status == m.INSURED]
	for workshop in sorted(workshops):
		if not insured or workshop not in allowed:
			continue
		floor, ceiling = allowed[workshop]
		yield m.EarlierInsurance(
			*earlier,
			workshop=workshop,
			settled=history.settled_insurance(employee, earlier, workshop, month),
			floor=floor,
			ceiling=ceiling,
			parameters=snapshot.insurance_parameters[insured[0].insurance_parameters],
			employer_relief=snapshot.workshops[workshop].employer_relief,
		)
