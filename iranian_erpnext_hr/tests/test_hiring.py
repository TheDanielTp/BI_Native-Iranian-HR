"""Hiring, exit, guarantees, training, appraisal and service in the group (design 15.11)."""

from fractions import Fraction

import frappe
from frappe.utils import add_days, getdate, today
from rahparvaz.memorandum import posting as memorandum

from iranian_erpnext_hr.engine.rounding import to_rial
from iranian_erpnext_hr.iranian_erpnext_hr.doctype.employee_settlement.employee_settlement import (
	reason_of_end,
)
from iranian_erpnext_hr.iranian_erpnext_hr.doctype.employment_contract.employment_contract import make_renewal
from iranian_erpnext_hr.iranian_erpnext_hr.report.group_headcount_and_cost import group_headcount_and_cost
from iranian_erpnext_hr.personnel import boarding, terms, training
from iranian_erpnext_hr.settlement import TERMINATION, bulk, case
from iranian_erpnext_hr.snapshot import choices
from iranian_erpnext_hr.tests import fixtures as fx
from iranian_erpnext_hr.tests.test_orders import NEXT_YEAR, OrderTestCase
from iranian_erpnext_hr.tests.test_personnel import COMPANY, PARENT, START, PersonnelTestCase
from iranian_erpnext_hr.tests.test_posting import COMPANY as POSTED
from iranian_erpnext_hr.tests.test_posting import MONTH
from iranian_erpnext_hr.tests.test_settlement import SettlementCase


def designation():
	if not frappe.db.exists("Designation", "_Test Track Worker"):
		frappe.get_doc({"doctype": "Designation", "designation_name": "_Test Track Worker"}).insert()
	return "_Test Track Worker"


def make_appraisals(company, scores, submit=True):
	"""``scores`` are {employee: final score}. The scores are set as they would be calculated."""
	cycle = frappe.get_doc(
		{
			"doctype": "Appraisal Cycle",
			"cycle_name": f"_Test {frappe.generate_hash(length=6)}",
			"company": company,
			"start_date": "2020-01-01",
			"end_date": "2020-12-31",
			"kra_evaluation_method": "Manual Rating",
		}
	).insert()
	for employee, score in scores.items():
		doc = frappe.get_doc(
			{
				"doctype": "Appraisal",
				"naming_series": "HR-APR-.YYYY.-",
				"employee": employee,
				"company": company,
				"appraisal_cycle": cycle.name,
			}
		)
		doc.flags.ignore_validate = True
		doc.insert()
		doc.db_set({"final_score": score, "docstatus": 1 if submit else 0})
	return cycle.name


def make_scale(company, *rows):
	"""``rows`` are (score from, percentage, amount)."""
	return (
		frappe.get_doc(
			{
				"doctype": "Appraisal Scale",
				"title": f"_Test {frappe.generate_hash(length=6)}",
				"company": company,
				"rows": [
					{"from_score": score, "raise_rate": rate, "amount": amount}
					for score, rate, amount in rows
				],
			}
		)
		.insert()
		.name
	)


class TestRequisition(PersonnelTestCase):
	def setUp(self):
		super().setUp()
		self.control("Refuse")
		self.asks = self.person()

	def control(self, value):
		frappe.db.set_value("Payroll Company Settings", COMPANY, "headcount_control", value)

	def approve_headcount(self, *rows):
		return (
			frappe.get_doc(
				{
					"doctype": "Headcount Approval",
					"company": COMPANY,
					"year": 1470,
					"approving_company": PARENT,
					"approved_on": START,
					"rows": rows,
				}
			)
			.insert()
			.submit()
		)

	def requisition(self, number=1, status="Open & Approved", **values):
		return frappe.get_doc(
			{
				"doctype": "Job Requisition",
				"naming_series": "HR-HIREQ-",
				"designation": designation(),
				"no_of_positions": number,
				"expected_compensation": 1,
				"status": status,
				"company": COMPANY,
				"requested_by": self.asks,
				"posting_date": today(),
				"expected_by": START,
				"description": "Test",
				"ir_site": self.site,
				"ir_contract_kind": "Full Time",
				**values,
			}
		).insert()

	def test_the_open_places_of_all_requisitions_count(self):
		self.approve_headcount({"number": 3})
		fx.make_contract(self.person())
		first = self.requisition(number=2, status="Pending")  # asking is always possible
		self.requisition()
		with self.refused("3 people are approved. With the open places of all requisitions it would be 4"):
			first.update({"status": "Open & Approved"}).save()
		first.reload().update({"status": "Open & Approved", "no_of_positions": 1}).save()
		first.update({"description": "Better text"}).save()  # not asked again
		self.assertEqual(first.status, "Open & Approved")

	def test_a_row_that_does_not_fit(self):
		self.approve_headcount({"number": 5, "contract_kind": "Part Time"})
		with self.refused("no row for this requisition"):
			self.requisition()
		self.control("Off")
		self.requisition()

	def test_who_still_takes_a_place_later(self):
		"""Somebody whose contract runs out may be renewed; somebody whose work was ended leaves the place free."""
		self.approve_headcount({"number": 1})
		later = add_days(START, 60)
		contract = fx.make_contract(self.person(), term="Fixed Term", to_date=add_days(START, 30))
		with self.refused("it would be 2"):
			self.requisition(expected_by=later)
		contract.db_set("ended_on", add_days(START, 30))
		self.requisition(expected_by=later)

	def test_from_the_offer_to_the_last_place(self):
		self.approve_headcount({"number": 2})
		requisition = self.requisition(number=2)
		opening = frappe.get_doc(
			{
				"doctype": "Job Opening",
				"job_title": f"_Test {requisition.name}",
				"designation": designation(),
				"company": COMPANY,
				"status": "Open",
				"job_requisition": requisition.name,
			}
		).insert()
		applicant = frappe.get_doc(
			{
				"doctype": "Job Applicant",
				"applicant_name": "_Test Applicant",
				"email_id": "applicant.7d@example.com",
				"job_title": opening.name,
				"status": "Accepted",
			}
		).insert()
		offer = frappe.get_doc(
			{
				"doctype": "Job Offer",
				"job_applicant": applicant.name,
				"applicant_name": "_Test Applicant",
				"applicant_email": "applicant.7d@example.com",
				"offer_date": today(),
				"designation": designation(),
				"company": COMPANY,
				"status": "Accepted",
			}
		).insert()
		hired = self.person(job_offer=offer.name)
		contract = fx.make_contract(hired, term="Fixed Term", to_date=add_days(START, 30))
		self.assertEqual(contract.job_requisition, requisition.name, "found through the offer")
		self.assertEqual(requisition.reload().status, "Open & Approved", "one place is open")
		renewal = make_renewal(contract.name)
		renewal.update({"to_date": add_days(START, 90)}).insert()
		self.assertFalse(renewal.job_requisition)

		waiting = fx.make_contract(self.person(), submit=False, job_requisition=requisition.name)
		second = fx.make_contract(self.person(), job_requisition=requisition.name)
		requisition.reload()
		self.assertEqual((requisition.status, getdate(requisition.completed_on)), ("Filled", getdate()))
		with self.refused("so nobody can be hired for it"):
			fx.make_contract(self.person(), job_requisition=requisition.name)
		with self.refused("so nobody can be hired for it"):
			waiting.submit()  # written before the last place was taken
		second.reload().cancel()
		requisition.reload()
		self.assertEqual((requisition.status, requisition.completed_on), ("Open & Approved", None))

	def test_a_requisition_of_another_company(self):
		self.control("Off")
		with self.refused("does not belong"):
			self.requisition(company=PARENT)


class TestBoarding(PersonnelTestCase):
	def test_usual_tasks_are_only_rows(self):
		for doctype in boarding.TASKS:
			rows = boarding.usual_tasks(doctype)
			doc = frappe.get_doc(
				{"doctype": doctype, "title": f"_Test {doctype}", "activities": rows}
			).insert()
			self.assertEqual(len(doc.activities), len(rows))
		with self.refused("no usual tasks"):
			boarding.usual_tasks("Employee")
		with self.set_user(fx.make_user("boarding stranger", "Payroll User", company=COMPANY)):
			with self.refused(kind=frappe.PermissionError):
				boarding.usual_tasks("Employee Separation Template")


class TestExit(SettlementCase):
	def separation(self, employee, day):
		frappe.get_doc(
			{
				"doctype": "Holiday List Assignment",
				"applicable_for": "Employee",
				"assigned_to": employee,
				"holiday_list": fx.holiday_list(),
				"from_date": MONTH.start,
			}
		).insert().submit()
		return (
			frappe.get_doc(
				{
					"doctype": "Employee Separation",
					"employee": employee,
					"company": POSTED,
					"boarding_begins_on": day,
					"activities": [{"activity_name": "_Test Keys"}],
				}
			)
			.insert()
			.submit()
		)

	def test_exit_tasks_before_the_settlement(self):
		self.posted()
		person = self.employees[2]
		self.leaves(person)
		control = lambda value: frappe.db.set_value(  # noqa: E731
			"Payroll Company Settings", POSTED, "exit_tasks_control", value
		)
		control("Refuse")
		doc = self.settlement(person, submit=False)
		with self.assertRaisesRegex(frappe.ValidationError, "no submitted Employee Separation"):
			doc.submit()
		separation = self.separation(person, MONTH.end)
		self.assertIn("_Test Keys", boarding.open_exit_tasks(person, MONTH.end))
		with self.assertRaisesRegex(frappe.ValidationError, "not finished"):
			doc.reload().submit()
		task = frappe.get_doc("Task", separation.reload().activities[0].task)
		task.update({"status": "Completed", "completed_on": today()}).save()
		self.assertIsNone(boarding.open_exit_tasks(person, MONTH.end))
		doc.reload().submit()

	def test_what_is_still_held_is_said(self):
		self.posted()
		person = self.employees[2]
		self.leaves(person)
		frappe.get_doc(
			{
				"doctype": "Employment Guarantee",
				"employee": person,
				"kind": "Cheque",
				"number": "77-1",
				"amount": 5,
			}
		).insert().submit()
		frappe.clear_messages()
		self.settlement(person)
		self.assertIn("77-1", " ".join(str(entry.get("message")) for entry in frappe.get_message_log()))


class TestGuarantee(PersonnelTestCase):
	def guarantee(self, person=None, **values):
		return frappe.get_doc(
			{
				"doctype": "Employment Guarantee",
				"employee": person or self.person(),
				"kind": "Promissory Note",
				"number": frappe.generate_hash(length=8),
				"amount": 500_000_000,
				**values,
			}
		).insert()

	def memorandum_accounts(self):
		parent = frappe.db.get_value(
			"Account", {"company": COMPANY, "is_group": 1, "root_type": "Asset"}, order_by="lft"
		)
		names = []
		for title, group in (("Group", 1), ("Kept", 0), ("Contra", 0)):
			account = frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": f"_Test Guarantees {title}",
					"company": COMPANY,
					"parent_account": names[0] if names else parent,
					"is_group": group,
					"is_memorandum": 1,
				}
			).insert()
			names.append(account.name)
		return names[1:]

	def test_from_receiving_it_to_giving_it_back(self):
		doc = self.guarantee(received_on=add_days(today(), -10)).submit()
		self.assertEqual((doc.status, doc.company), ("Held", COMPANY))
		for day in (add_days(today(), -11), add_days(today(), 1)):
			with self.refused("before the guarantee was received, or in the future"):
				doc.reload().release("Given Back", day)
		with self.refused("why it was collected"):
			doc.reload().release("Collected", today())
		doc.reload().release("Given Back", today(), "To the employee")
		self.assertEqual((doc.reload().status, doc.release_note), ("Given Back", "To the employee"))
		with self.refused("does not hold"):
			doc.release("Collected", today(), "Late")
		doc.reload().take_back()
		self.assertEqual((doc.reload().status, doc.released_on), ("Held", None))
		doc.cancel()
		self.assertEqual(doc.reload().status, "Cancelled")

	def test_the_memorandum_vouchers(self):
		doc = self.guarantee().submit()
		with self.refused("does not name the memorandum accounts"):
			doc.make_voucher()
		kept, contra = self.memorandum_accounts()
		settings = frappe.get_doc("Payroll Company Settings", COMPANY)
		cash = frappe.db.get_value("Account", {"company": COMPANY, "is_group": 0, "is_memorandum": 0})
		settings.update({"guarantee_account": cash, "guarantee_contra_account": contra})
		with self.refused("not a memorandum account"):
			settings.save()
		settings.reload().update({"guarantee_account": kept, "guarantee_contra_account": contra}).save()

		entry = frappe.get_doc("Journal Entry", doc.make_voucher())
		self.assertEqual(entry.docstatus, 0, "accounting submits it")
		with self.refused("recorded already"):
			doc.make_voucher()
		entry.submit()
		self.assertEqual(memorandum.balance(COMPANY, kept), 500_000_000)
		self.assertFalse(frappe.db.exists("GL Entry", {"voucher_no": entry.name}))
		frappe.db.savepoint("before_refusal")
		with self.refused(kind=frappe.LinkExistsError):
			doc.reload().cancel()  # its voucher is submitted
		frappe.db.rollback(save_point="before_refusal")
		doc.reload().release("Given Back", today())
		back = frappe.get_doc("Journal Entry", doc.make_voucher()).submit()
		self.assertEqual([memorandum.balance(COMPANY, account) for account in (kept, contra)], [0, 0])
		with self.refused("voucher of the release"):
			doc.reload().take_back()
		back.reload().cancel()  # accounting cancels it itself
		doc.reload().take_back()

	def test_who_sees_and_changes_it(self):
		user = fx.make_user("guarantee owner", "Employee")
		person = self.person(user_id=user)
		doc, other = self.guarantee(person).submit(), self.guarantee().submit()
		with self.set_user(user):
			self.assertEqual(frappe.get_list("Employment Guarantee", pluck="name"), [doc.name])
			self.assertFalse(frappe.get_doc("Employment Guarantee", other.name).has_permission("read"))
		with self.set_user(fx.make_user("guarantee clerk", "HR User", company=COMPANY)):
			with self.refused(kind=frappe.PermissionError):
				frappe.get_doc("Employment Guarantee", doc.name).release("Given Back", today())


class TestAppraisalInARaise(OrderTestCase):
	def test_the_scale_adds_to_the_raise(self):
		self.new_year()
		good, weak, none = (self.hired(10_000_000) for _number in range(3))
		values = {
			"appraisal_cycle": make_appraisals(COMPANY, {good: 4.2, weak: 1.5}),
			"appraisal_scale": make_scale(COMPANY, (2, 1, 0), (4, 5, 0)),
		}
		rows = {row.employee: row for row in self.raise_run(**values).rows}
		self.assertEqual(rows[good].new_wage, 10_000_000 * 125 // 100 + 500_000)
		for person in (weak, none):  # below the scale, and without an appraisal
			self.assertEqual(rows[person].new_wage, 10_000_000 * 120 // 100 + 500_000)
		self.assertIn("4.2", rows[good].note)
		self.assertIn("No submitted appraisal", rows[none].note)
		run = self.raise_run(**values).insert()
		self.assertEqual(
			self.order_of(good, NEXT_YEAR).kind, "Hire", "nothing changes before it is submitted"
		)
		run.submit()
		self.assertEqual(self.order_of(good, NEXT_YEAR).wage, 13_000_000)

	def test_what_a_scale_refuses(self):
		with self.refused("same score"):
			make_scale(COMPANY, (1, 1, 0), (1, 2, 0))
		with self.refused("zero or more"):
			make_scale(COMPANY, (1, -1, 0))
		self.new_year()
		cycle = make_appraisals(COMPANY, {})
		with self.refused("Choose the Appraisal Scale"):
			self.raise_run(appraisal_cycle=cycle)
		with self.refused("does not belong"):
			self.raise_run(appraisal_cycle=cycle, appraisal_scale=make_scale(PARENT, (1, 1, 0)))


class TestAppraisalInABatch(SettlementCase):
	def test_a_batch_from_an_appraisal(self):
		month = fx.open_month(POSTED, MONTH)
		good, fair, weak = self.employees[:3]
		cycle = make_appraisals(POSTED, {good: 4, fair: 3, weak: 1})
		item = frappe.db.get_value("Salary Component", {"salary_component_abbr": "JOB"})
		batch = frappe.get_doc(
			{
				"doctype": "Payroll Item Batch",
				"title": "_Test Bonus",
				"payroll_month": month.name,
				"mode": "Pay with the Slip",
				"appraisal_cycle": cycle,
				"appraisal_scale": make_scale(POSTED, (3, 0, 10_000_000), (4, 0, 20_000_000)),
				"salary_component": item,
				"rows": [{"employee": weak, "salary_component": item, "amount": 7}],
			}
		)
		batch.fill_from_appraisal()
		batch.fill_from_appraisal()  # again: replaced, not repeated
		self.assertEqual(
			{row.employee: row.amount for row in batch.rows}, {weak: 7, good: 20_000_000, fair: 10_000_000}
		)
		batch.insert().submit()
		self.assertEqual(batch.total, 30_000_007)


class TestTraining(SettlementCase):
	def event(self, *people, **values):
		return (
			frappe.get_doc(
				{
					"doctype": "Training Event",
					"event_name": f"_Test {frappe.generate_hash(length=6)}",
					"event_status": "Completed",
					"type": "Workshop",
					"company": POSTED,
					"location": "Test",
					"start_time": f"{MONTH.start} 08:00:00",
					"end_time": f"{MONTH.end} 16:00:00",
					"introduction": "Test",
					"employees": [
						{"employee": person, "attendance": attendance, "status": "Open"}
						for person, attendance in people
					],
					**values,
				}
			)
			.insert()
			.submit()
		)

	def test_hours_of_the_event_and_of_the_result(self):
		first, second, third, _fourth = self.employees
		with_result = self.event((first, "Present"), (second, "Present"), (third, "Absent"), ir_hours=6)
		frappe.get_doc(
			{
				"doctype": "Training Result",
				"training_event": with_result.name,
				"employees": [{"employee": first, "hours": 2.5}, {"employee": second}],
			}
		).insert().submit()
		self.event((first, "Present"), ir_hours=9, event_status="Scheduled")  # not held yet
		self.event((first, "Present"), ir_hours=9, event_status="Cancelled")
		unknown = self.event((third, "Present"))
		found, missing = training.hours(MONTH.start, MONTH.end)
		mine = sorted((employee, hours) for employee, _day, hours in found if employee in self.employees)
		self.assertEqual(mine, [(first, 2.5), (second, 6)])
		self.assertEqual(missing, [unknown.event_name])

		self.posted()
		filters = {"company": POSTED, "from_date": MONTH.start, "to_date": MONTH.end}
		_columns, rows, message, *_rest = group_headcount_and_cost.execute(filters)
		self.assertEqual(sum(row["training"] * row["average_number"] for row in rows), 8.5 * 60)
		self.assertIn(unknown.event_name, message)


class TestServiceInTheGroup(SettlementCase):
	def policy(self, answer):
		for name in frappe.get_all("Payroll Policy", {"company": POSTED, "docstatus": 1}, pluck="name"):
			frappe.db.set_value("Payroll Policy", name, "group_service", answer)
			frappe.clear_document_cache("Payroll Policy", name)

	def serve(self, person, *rows):
		"""``rows`` are (first day, last day, unpaid days, settled)."""
		doc = frappe.get_doc("Employee", person)
		doc.set("ir_group_service", [])
		for first, last, unpaid, settled in rows:
			doc.append(
				"ir_group_service",
				{
					"company_name": "Sister",
					"from_date": first,
					"to_date": last,
					"unpaid_days": unpaid,
					"severance_settled": settled,
				},
			)
		return doc.save()

	def test_the_policy_decides_whether_it_counts(self):
		self.posted()
		person, start = self.employees[2], MONTH.start
		self.serve(
			person,
			(add_days(start, -900), add_days(start, -800), 0, 1),  # settled there
			(add_days(start, -365), add_days(start, -1), 10, 0),
		)
		self.leaves(person)
		own = self.settlement(person, submit=False)
		self.assertEqual((own.group_service_days, own.service_days), (0, MONTH.days))
		self.policy(choices.GROUP_COUNTED)
		doc = self.settlement(person, submit=False)
		self.assertEqual((doc.group_service_days, doc.service_days), (355, MONTH.days))
		self.assertEqual(
			self.amounts(doc)["severance"],
			to_rial(30 * fx.DAILY_WAGE * Fraction(MONTH.days + 355, 365)),
		)
		self.assertEqual(self.amounts(doc)["eid"], self.amounts(own)["eid"], "only the severance counts it")
		yearly = self.settlement(person, purpose="Yearly", submit=False)
		self.assertEqual(yearly.group_service_days, 0)

	def test_what_the_personnel_file_refuses(self):
		person, start = self.employees[2], MONTH.start
		for rows, message in (
			([(add_days(start, -10), start, 0, 0)], "overlaps the contract"),
			([(add_days(start, -10), add_days(start, -1), 11, 0)], "days without pay"),
			(
				[
					(add_days(start, -9), add_days(start, -5), 0, 0),
					(add_days(start, -5), add_days(start, -1), 0, 0),
				],
				"overlap",
			),
		):
			with self.subTest(message), self.assertRaisesRegex(frappe.ValidationError, message):
				self.serve(person, *rows)

	def test_somebody_who_left_and_came_back(self):
		"""The severance of the first time belongs to its own settlement, and the months away count for nothing."""
		person = self.employees[2]
		first_end, again, day = MONTH.end, MONTH.after(4).start, MONTH.after(5).end
		fx.make_order(person, kind="End", last_day=first_end, end_reason="Contract End")
		fx.make_contract(person, from_date=again)
		fx.make_order(person, effective_from=again)
		self.assertIsNone(terms.left_on(person, day), "the leaving date is still that of the first time")
		self.assertIn(person, [row.name for row in bulk.employed(POSTED, day)])
		self.assertNotIn(person, [row.name for row in bulk.employed(POSTED, add_days(again, -1))])
		self.serve(
			person,
			(add_days(MONTH.start, -30), add_days(MONTH.start, -1), 0, 0),  # before the first time
			(add_days(first_end, 1), add_days(again, -1), 0, 0),  # between the two
		)
		service = lambda on: case.service(person, on, TERMINATION, None)[:2]  # noqa: E731
		self.assertEqual(service(first_end), (MONTH.start, first_end))
		self.assertEqual(service(day), (again, day))
		self.assertEqual(case.group_service(person, first_end)[0], 30)
		self.assertEqual(case.group_service(person, day)[0], (again - first_end).days - 1)
		self.assertEqual(case.eid_months(person, day), 3, "month 1, and months 5 and 6")
		second_end = add_days(day, -10)
		fx.make_order(person, kind="End", last_day=second_end, end_reason="Resignation")
		self.assertEqual(service(day), (again, second_end))
		self.assertEqual(
			service(first_end), (MONTH.start, first_end), "the first settlement can still be made"
		)
		self.assertEqual(
			[reason_of_end(person, on) for on in (first_end, day)], ["Contract End", "Resignation"]
		)
