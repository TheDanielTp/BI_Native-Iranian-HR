"""What the documents say about one person on one day, for ``engine.settlement``: the daily bases, the service, the Eid
months and the leave balance. Settlements and provisions read the same."""

from fractions import Fraction

import frappe
from frappe.utils import add_days, cint, flt, getdate

from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine import settlement as s
from iranian_erpnext_hr.engine.earnings import Items, SegmentPay
from iranian_erpnext_hr.engine.errors import CalculationError
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import terms
from iranian_erpnext_hr.records import ACTIVE, LINE, RECORD, store
from iranian_erpnext_hr.settlement import SETTLEMENT, TERMINATION, YEARLY
from iranian_erpnext_hr.snapshot import versions
from iranian_erpnext_hr.snapshot.person import PersonMonth

NEVER = getdate("2999-12-31")


def policy_doc(company, day):
	return frappe.get_cached_doc(versions.POLICY, versions.policy_of(company, PayrollMonth.of(day)))


def last_day_of_work(employee, day):
	left = frappe.db.get_value("Employee", employee, "relieving_date")
	return min(getdate(day), getdate(left)) if left else getdate(day)


def bases(employee, day):
	"""``(fixed, total, site)`` of one day on the person's last day of work up to ``day``, by today's orders and policy."""
	day = last_day_of_work(employee, day)
	person = PersonMonth(employee, PayrollMonth.of(day))
	snapshot = person.snapshot()
	number = _jalali_day(day)
	segment = next(
		(entry for entry in snapshot.segments if entry.first_day <= number <= entry.last_day),
		snapshot.segments[-1],
	)
	pay = SegmentPay(snapshot, Items(snapshot.policy), segment)
	site = next((entry.site for entry in reversed(segment.work)), None)
	return pay.daily_base(m.FIXED_WAGE), pay.daily_base(m.TOTAL_WAGE), site


def _jalali_day(day):
	from rahparvaz.localization.calendar import to_jalali

	return to_jalali(day).day


def first_day(employee):
	contracts = terms.contracts_of(employee)
	if contracts:
		return getdate(contracts[0].from_date)
	return getdate(frappe.db.get_value("Employee", employee, "date_of_joining"))


def earlier_settlements(employee, before, leave_out=None, purposes=(TERMINATION, YEARLY)):
	return frappe.get_all(
		SETTLEMENT,
		filters={
			"employee": employee,
			"docstatus": 1,
			"purpose": ("in", purposes),
			"settlement_date": ("<", before),
			"name": ("!=", leave_out or ""),
		},
		fields=["name", "purpose", "service_to", "settlement_date", "record"],
		order_by="settlement_date asc",
	)


def service(employee, day, purpose, yearly_severance, leave_out=None):
	"""``(first, last, severance paid on account)`` of the service a severance counts."""
	day = getdate(day)
	first = first_day(employee)
	earlier = earlier_settlements(employee, add_days(day, 1), leave_out)
	paid = 0
	if purpose == YEARLY:
		year_start = PayrollMonth(PayrollMonth.of(day).year, 1).start
		first = max(first, year_start)
		if earlier:
			first = max(first, add_days(getdate(earlier[-1].service_to or earlier[-1].settlement_date), 1))
	elif yearly_severance == s.FINAL:
		yearly = [entry for entry in earlier if entry.purpose == YEARLY]
		if yearly:
			first = max(first, add_days(getdate(yearly[-1].service_to), 1))
	elif yearly_severance == s.ON_ACCOUNT:
		paid = sum(
			amount_of(entry.record, m.SEVERANCE)
			for entry in earlier
			if entry.purpose == YEARLY and entry.record and getdate(entry.service_to) >= first
		)
	return first, last_day_of_work(employee, day), paid


def amount_of(record, rule):
	return int(
		sum(
			flt(row.amount)
			for row in frappe.get_all(
				LINE, {"parent": record, "parenttype": RECORD, "rule": rule}, ["amount"]
			)
		)
	)


def unpaid_days(employee, first, last):
	"""Days without pay in the approved records of the months between the two days."""
	total = 0
	months = frappe.get_all(
		RECORD,
		filters={"employee": employee, "status": ACTIVE, "salary_slip": ("is", "set")},
		pluck="name",
	)
	for name in months:
		snapshot, _result = store.read(name)
		month = PayrollMonth(snapshot.year, snapshot.month)
		if month.end < first or month.start > last:
			continue
		total += sum(work.unpaid_days for segment in snapshot.segments for work in segment.work)
	return total


def service_length(first, last, unpaid):
	"""``(days, months)``: calendar days less unpaid ones, and Jalali months with the rest of a month in thirtieths."""
	days = max((last - first).days + 1 - unpaid, 0)
	start, end = PayrollMonth.of(first), PayrollMonth.of(last)
	months = Fraction(0)
	month = start
	while month <= end:
		begin, finish = max(first, month.start), min(last, month.end)
		worked = (finish - begin).days + 1
		months += 1 if worked == month.days else Fraction(worked, 30)
		month = month.after(1)
	months -= Fraction(unpaid, 30)
	return days, max(months, Fraction(0))


def eid_months(employee, day):
	"""Months of the Jalali year up to the day on which the person was employed, each part month by its days."""
	day = getdate(day)
	joined, left = frappe.db.get_value("Employee", employee, ["date_of_joining", "relieving_date"])
	first, last = (
		max(getdate(joined), PayrollMonth(PayrollMonth.of(day).year, 1).start),
		min(day, getdate(left or NEVER)),
	)
	total, month = Fraction(0), PayrollMonth.of(first)
	while first <= last and month.start <= last:
		begin, finish = max(first, month.start), min(last, month.end)
		if begin <= finish:
			total += Fraction((finish - begin).days + 1, month.days)
		month = month.after(1)
	return total


def eid_paid(employee, day, leave_out=None):
	"""Eid in the approved records of the day's Jalali year, up to the day: a later month or settlement does not count."""
	day = getdate(day)
	year = PayrollMonth.of(day).year
	record, line, month = (frappe.qb.DocType(name) for name in (RECORD, LINE, "Payroll Month"))
	settlement = frappe.qb.DocType(SETTLEMENT)
	query = (
		frappe.qb.from_(line)
		.join(record)
		.on(record.name == line.parent)
		.join(month)
		.on(month.name == record.payroll_month)
		.left_join(settlement)
		.on(settlement.name == record.settlement)
		.select(line.amount)
		.where((record.employee == employee) & (record.status == ACTIVE) & (line.rule == m.EID))
		.where((month.year == year) & (month.start_date <= day))
		.where(record.settlement.isnull() | (settlement.settlement_date <= day))
	)
	if leave_out:
		query = query.where((record.settlement.isnull()) | (record.settlement != leave_out))
	return int(sum(flt(row[0]) for row in query.run()))


def leave_balance(employee, company, day):
	"""The balance of the settings' yearly leave type, or None when the settings name none."""
	leave_type = frappe.get_cached_value("Payroll Company Settings", company, "yearly_leave_type")
	if not leave_type:
		return None
	from hrms.hr.doctype.leave_application.leave_application import get_leave_balance_on

	return flt(get_leave_balance_on(employee, leave_type, getdate(day)))


def wage_values(day):
	"""``(minimum daily wage, Eid days, Eid cap days)`` of the wage parameter set of the day."""
	doc = frappe.get_cached_doc(
		versions.PARAMETER_SET, versions.parameter_set_on(versions.WAGE, getdate(day))
	)
	if not cint(doc.eid_days) or not cint(doc.eid_cap_days):
		raise CalculationError("The wage parameter set {0} does not give the Eid days.", doc.name)
	return int(doc.minimum_daily_wage), cint(doc.eid_days), cint(doc.eid_cap_days)


def case(employee, company, day, purpose, reason=None, leave_days=None, unpaid_before=0, leave_out=None):
	"""``(engine Case, facts for the form)`` of one person on one day."""
	terms_ = versions.terms(policy_doc(company, last_day_of_work(employee, day)))
	fixed, total, site = bases(employee, day)
	first, last, paid = service(employee, day, purpose, terms_.yearly_severance, leave_out)
	unpaid = unpaid_days(employee, first, last) + cint(unpaid_before)
	days, months = service_length(first, last, unpaid)
	minimum, eid_days, eid_cap = wage_values(last)
	eid_done = eid_paid(employee, day, leave_out)
	found = s.Case(
		purpose={TERMINATION: s.TERMINATION, YEARLY: s.YEARLY}[purpose],
		terms=terms_,
		fixed_daily=fixed,
		total_daily=total,
		minimum_daily=minimum,
		eid_days=eid_days,
		eid_cap_days=eid_cap,
		reason=reason,
		service_days=days,
		service_months=months,
		severance_paid=paid,
		eid_months=eid_months(employee, day),
		eid_paid=eid_done,
		leave_days=Fraction(repr(float(leave_days or 0))),
	)
	facts = frappe._dict(
		site=site,
		service_from=first,
		service_to=last,
		unpaid_days=unpaid,
		service_days=days,
		service_months=float(months),
		severance_paid=paid,
		eid_months=float(found.eid_months),
		eid_paid=eid_done,
	)
	return found, facts
