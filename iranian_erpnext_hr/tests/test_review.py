"""Two-step orders, marks on slips, the pivot of the pay and the Eid days of one person (design 15.12)."""

from fractions import Fraction
from unittest.mock import patch

import frappe
from frappe.desk.query_report import run as run_report
from frappe.model.workflow import apply_workflow, get_transitions
from frappe.utils import add_days

from iranian_erpnext_hr.engine.rounding import to_rial
from iranian_erpnext_hr.iranian_erpnext_hr.doctype.payroll_month.payroll_month import get_checklist
from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import approval, terms
from iranian_erpnext_hr.records import review
from iranian_erpnext_hr.settlement import bulk
from iranian_erpnext_hr.tests import fixtures as fx
from iranian_erpnext_hr.tests.test_month import MonthTestCase
from iranian_erpnext_hr.tests.test_orders import NEXT_YEAR, OrderTestCase
from iranian_erpnext_hr.tests.test_personnel import COMPANY
from iranian_erpnext_hr.tests.test_posting import COMPANY as POSTED
from iranian_erpnext_hr.tests.test_posting import MONTH
from iranian_erpnext_hr.tests.test_settlement import SettlementCase

FIRST, SECOND = PayrollMonth(1470, 1), PayrollMonth(1470, 2)
LATER = SECOND.start


class TestTwoStepOrders(OrderTestCase):
	def setUp(self):
		super().setUp()
		self.person_ = self.hired()
		self.hr = fx.make_user("order hr", "HR Manager", company=COMPANY)
		self.payroll = fx.make_user("order payroll", "Payroll Manager", company=COMPANY)
		self.both = fx.make_user("order both", "HR Manager", "Payroll Manager", company=COMPANY)
		self.steps(approval.TWO_STEPS)

	def steps(self, value):
		frappe.get_doc("Payroll Company Settings", COMPANY).update({"order_approval": value}).save()

	def draft(self, **values):
		return fx.make_order(
			self.person_, "Promotion", submit=False, **{"effective_from": LATER, "wage": 8_000_000, **values}
		)

	def act(self, user, order, action):
		with self.set_user(user):
			return apply_workflow(frappe.get_doc(terms.ORDER, order.name).as_dict(), action)

	def actions(self, user, order):
		with self.set_user(user):
			return sorted({row.action for row in get_transitions(frappe.get_doc(terms.ORDER, order.name))})

	def test_hr_then_payroll(self):
		order = self.draft()
		self.assertEqual((order.approval_state, order.checked_by), (approval.DRAFT, None))
		self.assertEqual(self.actions(self.hr, order), [approval.SEND])
		self.assertEqual(self.actions(self.payroll, order), [])
		self.act(self.hr, order, approval.SEND)
		order.reload()
		self.assertEqual((order.docstatus, order.checked_by), (0, self.hr))
		self.assertEqual(self.order_of(self.person_, LATER).kind, "Hire", "nothing is in force yet")
		self.assertEqual(self.actions(self.payroll, order), [approval.APPROVE, approval.BACK])
		self.act(self.payroll, order, approval.APPROVE)
		order.reload()
		self.assertEqual((order.docstatus, order.approval_state), (1, approval.APPROVED))
		self.assertEqual(self.order_of(self.person_, LATER).name, order.name)
		order.cancel()
		self.assertEqual(order.approval_state, approval.CANCELLED)

	def test_a_plain_submit_does_not_skip_a_step(self):
		order = self.draft()
		for user in (self.hr, self.payroll):
			with self.set_user(user), self.refused("HR has to check this order first"):
				frappe.get_doc(terms.ORDER, order.name).submit()
		self.act(self.hr, order, approval.SEND)
		other_hr = fx.make_user("order hr two", "HR Manager", company=COMPANY)
		with self.set_user(other_hr), self.refused(kind=frappe.PermissionError):
			frappe.get_doc(terms.ORDER, order.name).submit()
		with self.set_user(self.payroll):
			frappe.get_doc(terms.ORDER, order.name).submit()
		self.assertEqual(order.reload().approval_state, approval.APPROVED)

	def test_two_people_not_two_roles(self):
		order = self.draft()
		self.act(self.both, order, approval.SEND)
		with self.refused("Somebody else has to approve it"):
			self.act(self.both, order, approval.APPROVE)
		self.act(self.payroll, order, approval.APPROVE)

	def test_what_was_checked_is_not_changed(self):
		order = self.draft()
		self.act(self.hr, order, approval.SEND)
		for change in ({"wage": 9_000_000}, {"effective_from": add_days(LATER, 1)}):
			with self.subTest(change), self.set_user(self.payroll):
				with self.refused("Send it back before you change it"):
					frappe.get_doc(terms.ORDER, order.name).update(change).save()
				with self.refused("Send it back before you change it"):
					frappe.get_doc(terms.ORDER, order.name).update(change).submit()
		with self.set_user(
			self.payroll
		):  # nothing changed: a save is no harm, and nobody can claim to have checked it
			same = frappe.get_doc(terms.ORDER, order.name).update({"checked_by": self.payroll})
			same.save()
		self.assertEqual(order.reload().checked_by, self.hr)
		self.act(self.payroll, order, approval.BACK)
		order.reload()
		self.assertEqual((order.approval_state, order.checked_by), (approval.DRAFT, None))
		order.update({"wage": 9_000_000}).save()

	def test_one_step_as_before(self):
		self.steps("One Step")
		order = self.draft()
		self.assertEqual(self.actions(self.hr, order), [approval.APPROVE])
		with self.set_user(self.hr):
			frappe.get_doc(terms.ORDER, order.name).submit()
		self.assertEqual(order.reload().approval_state, approval.APPROVED)

	def test_a_group_order_needs_a_second_person(self):
		self.new_year()
		with self.set_user(self.both):
			run = self.raise_run().insert()
			with self.refused("Somebody else has to do this step"):
				run.submit()
		with self.set_user(self.hr), self.refused(kind=frappe.PermissionError):
			frappe.get_doc("Personnel Order Run", run.name).submit()
		with self.set_user(self.payroll):
			frappe.get_doc("Personnel Order Run", run.name).submit()
		order = self.order_of(self.person_, NEXT_YEAR)
		self.assertEqual((order.kind, order.approval_state), ("Yearly Raise", approval.APPROVED))

	def test_a_workflow_that_was_switched_off(self):
		order = self.draft()
		self.act(self.hr, order, approval.SEND)
		frappe.get_doc("Workflow", approval.WORKFLOW).update({"is_active": 0}).save()
		with self.set_user(self.payroll), self.refused("no Workflow of Personnel Order is active"):
			frappe.get_doc(terms.ORDER, order.name).submit()
		with self.refused("is not active"):
			self.steps(approval.TWO_STEPS)

	def test_a_role_of_the_company_keeps_its_submit(self):
		frappe.get_doc({"doctype": "Role", "role_name": "_Test Site HR"}).insert()
		frappe.permissions.add_permission(terms.ORDER, "_Test Site HR")
		for right in ("write", "submit"):
			frappe.permissions.update_permission_property(terms.ORDER, "_Test Site HR", 0, right, 1)
		frappe.get_doc("Workflow", approval.WORKFLOW).delete()
		self.steps(approval.TWO_STEPS)
		site_hr = fx.make_user("order site", "_Test Site HR", company=COMPANY)
		order = self.draft()
		self.assertEqual(self.actions(site_hr, order), [])
		self.steps("One Step")
		self.assertEqual(self.actions(site_hr, order), [approval.APPROVE])

	def test_an_own_workflow_stays(self):
		workflow = frappe.get_doc("Workflow", approval.WORKFLOW)
		own = frappe.copy_doc(workflow).update({"workflow_name": "_Test Own Steps"}).insert()
		self.steps(approval.TWO_STEPS)
		self.assertEqual(
			frappe.get_all("Workflow", {"document_type": terms.ORDER, "is_active": 1}, pluck="name"),
			[own.name],
		)


class TestMarks(MonthTestCase):
	COMPANY, ABBR = "_Test Payroll Review", "_TPV"

	def setUp(self):
		super().setUp()
		self.one, self.two = self.hired("one"), self.hired("two")
		self.month = fx.run_month(self.COMPANY, FIRST, until="Calculated")

	def record(self, person):
		return fx.record_of(self.month, person)

	def rows(self, **filters):
		found = run_report(
			"Payroll Variance",
			filters={"payroll_month": self.month.name, "limit": 10, **filters},
			ignore_prepared_report=True,
		)
		return {row["employee"]: row for row in found["result"] if isinstance(row, dict)}

	def test_marks_are_shown_and_stop_nothing(self):
		self.assertEqual(self.rows(), {}, "nothing to remark")
		row = self.rows(everybody=1)[self.one]
		self.assertEqual(review.mark([row["record"]], "Checked"), 1)
		with self.refused("what is still open"):
			review.mark([self.record(self.two).name], "Questioned", " ")
		review.mark(frappe.as_json([self.record(self.two).name]), "Questioned", "Is the overtime right?")
		self.assertEqual(
			{p: r["review"] for p, r in self.rows().items()}, {self.one: "Checked", self.two: "Questioned"}
		)
		self.assertEqual(list(self.rows(review="Questioned")), [self.two])
		self.assertEqual(self.rows(review="Questioned")[self.two]["review_note"], "Is the overtime right?")
		state = get_checklist(self.month.name)
		self.assertEqual(state["questioned"], 1)
		self.assertIn("Checked: 1 of 2. Questioned: 1.", [row.get("detail") for row in state["rows"]])
		fx.approve(self.month)
		self.assertEqual(self.record(self.two).review, "Questioned", "the approved record still says it")
		self.assertIsNone(self.rows()[self.two]["record"])
		with self.refused("not approved yet"):
			review.mark([self.record(self.two).name])

	def test_a_new_calculation(self):
		names = [self.record(person).name for person in (self.one, self.two)]
		review.mark(names, "Checked")
		fx.step(self.month, "calculate", everybody=True)
		self.assertEqual(self.record(self.one).review, "Checked", "the same amounts")
		fx.step(self.month, "send_back", reason="More")
		fx.make_batch(self.month, (self.one, "JOB", 1_000_000))
		fx.go_on(self.month, "Calculated")
		self.assertEqual([self.record(p).review for p in (self.one, self.two)], [None, "Checked"])
		self.assertIsNone(self.record(self.one).reviewed_by)
		review.mark([self.record(self.one).name], "Questioned", "Why?")
		fx.step(self.month, "send_back", reason="More")
		fx.make_batch(self.month, (self.one, "JOB", 2_000_000))
		fx.go_on(self.month, "Calculated")
		self.assertEqual(self.record(self.one).review, "Questioned", "the question is still open")

	def test_who_may_mark(self):
		name = self.record(self.one).name
		for title, role, company in (
			("mark auditor", "Auditor", self.COMPANY),
			("mark stranger", "Payroll User", None),
			("mark hr", "HR Manager", self.COMPANY),
		):
			with self.subTest(title), self.set_user(fx.make_user(title, role, company=company)):
				with self.assertRaises(frappe.PermissionError):
					review.mark([name], "Checked")
		with self.set_user(fx.make_user("mark user", "Payroll User", company=self.COMPANY)):
			review.mark([name], "Checked")
		self.assertEqual(self.record(self.one).reviewed_by, "_test_mark_user@example.com")


class TestPivot(MonthTestCase):
	COMPANY, ABBR = "_Test Payroll Pivot", "_TPP"

	def pivot(self, **filters):
		found = run_report(
			"Payroll Pivot",
			filters={"company": self.COMPANY, "group_by": "Work Site", "side": "Earnings", **filters},
			ignore_prepared_report=True,
		)
		return found["columns"], [row for row in found["result"] if isinstance(row, dict)]

	def test_the_sums_are_those_of_the_slips(self):
		line = fx.make_site(self.COMPANY, "Line")
		one, two = self.hired("one"), self.hired("two", contract={"site": line})
		first = fx.run_month(self.COMPANY, FIRST)
		second = fx.run_month(self.COMPANY, SECOND, until="Calculated")
		ends = {"from_month": first.name, "to_month": second.name}
		earned = {
			(month.name, person): fx.slip_of(month, person).gross_pay
			for month in (first, second)
			for person in (one, two)
		}
		columns, rows = self.pivot(**ends, across="Pay Item")
		self.assertEqual(len(rows), 2)
		self.assertEqual(sum(row["total"] for row in rows), sum(earned.values()))
		at_line = next(row for row in rows if row["group_0"] == line)
		self.assertEqual(at_line["total"], earned[first.name, two] + earned[second.name, two])
		labels = {column["fieldname"]: column["label"] for column in columns}
		by_item = {labels[field]: value for field, value in at_line.items() if field.startswith("value_")}
		slips = [fx.slip_of(month, two) for month in (first, second)]
		self.assertEqual(
			by_item[fx.item("HOUSING")],
			sum(
				row.amount
				for slip in slips
				for row in slip.earnings
				if row.salary_component == fx.item("HOUSING")
			),
		)

		_columns, rows = self.pivot(**ends, group_by="Employee", then_by="Paid in Month")
		self.assertEqual(len(rows), 4)
		self.assertEqual(sorted(row["total"] for row in rows), sorted(earned.values()))
		self.assertEqual({row["employee_name"] for row in rows}, {"_Test Worker one", "_Test Worker two"})
		_columns, rows = self.pivot(from_month=first.name, side=None, across="Kind")
		slips = [fx.slip_of(first, person) for person in (one, two)]
		self.assertEqual(
			sum(row["total"] for row in rows),
			sum(
				slip.gross_pay + slip.total_deduction + sum(row.amount for row in slip.employer_contributions)
				for slip in slips
			),
		)

	def test_a_cost_split_shares_the_cost(self):
		person = self.hired("shared")
		company = frappe.get_cached_doc("Company", self.COMPANY)
		other = (
			frappe.get_doc(
				{
					"doctype": "Cost Center",
					"cost_center_name": "Pivot",
					"company": self.COMPANY,
					"parent_cost_center": frappe.db.get_value(
						"Cost Center", company.cost_center, "parent_cost_center"
					),
				}
			)
			.insert()
			.name
		)
		employee = frappe.get_doc("Employee", person)
		for center, share in ((company.cost_center, 75), (other, 25)):
			employee.append(
				"ir_cost_splits", {"from_date": FIRST.start, "cost_center": center, "share": share}
			)
		employee.save()
		month = fx.run_month(self.COMPANY, FIRST)
		_columns, rows = self.pivot(from_month=month.name, group_by="Cost Center", side="Cost")
		record = fx.record_of(month, person)
		cost = record.total_earnings + record.total_employer
		shares = {row["group_0"]: row["total"] for row in rows}
		self.assertEqual(sum(shares.values()), cost)
		self.assertAlmostEqual(shares[other], cost * 0.25, delta=20)

	def test_what_it_refuses(self):
		self.hired("one")
		first = fx.run_month(self.COMPANY, FIRST)
		for filters, message in (
			({"side": None}, "added together they mean nothing"),
			({"across": "Work Site"}, "chosen twice"),
			({"group_by": "salary"}, "cannot be grouped"),
			({"value": "net_pay"}, "cannot be grouped"),
			({"group_by": None}, "what to group by"),
		):
			with self.subTest(message), self.refused(message):
				self.pivot(from_month=first.name, **filters)
		stranger = fx.make_user("pivot stranger", "Payroll Manager")
		with self.set_user(stranger), self.assertRaises(frappe.PermissionError):
			self.pivot(from_month=first.name)


class TestEidDays(SettlementCase):
	def test_the_days_of_one_person(self):
		self.posted()
		person = self.employees[2]
		plain = self.amounts(self.settlement(person, purpose="Yearly", submit=False))
		year = Fraction(int(plain["eid"]) * 12)  # one month of twelve
		for change, days, expected in (
			("Increase by", 2, year * 7 / 60),
			("Decrease by", 2, year * 3 / 60),
			("Replace with", 30, year / 2),
		):
			with self.subTest(change):
				doc = self.settlement(
					person,
					purpose="Yearly",
					submit=False,
					eid_change=change,
					eid_change_days=days,
					eid_change_reason="Test",
				)
				self.assertFalse(doc.problems)
				self.assertAlmostEqual(self.amounts(doc)["eid"], to_rial(expected), delta=60)
				self.assertEqual(self.amounts(doc)["severance"], plain["severance"])
				self.assertEqual("lower than the days" in (doc.notes or ""), change == "Decrease by")
		too_many = self.settlement(
			person,
			purpose="Yearly",
			submit=False,
			eid_change="Decrease by",
			eid_change_days=6,
			eid_change_reason="Test",
		)
		self.assertIn("has only 5", too_many.problems[0].message)

	def test_a_change_needs_days_and_a_reason(self):
		self.posted()
		for values, message in (
			({"eid_change_days": 2}, "why the Eid days"),
			({"eid_change_reason": "Test"}, "by how many days"),
		):
			with self.subTest(message), self.assertRaisesRegex(frappe.ValidationError, message):
				self.settlement(self.employees[2], purpose="Yearly", eid_change="Increase by", **values)

	def test_from_the_list(self):
		self.posted()
		self.assertFalse(bulk.start_yearly(POSTED, str(MONTH.end)), "few people: done at once")
		names = frappe.get_all("Employee Settlement", {"company": POSTED, "purpose": "Yearly"}, pluck="name")
		self.assertEqual(len(names), 4)
		before = {name: self.amounts(frappe.get_doc("Employee Settlement", name)) for name in names}
		bulk.start_eid_change(frappe.as_json(names[:2]), "Replace with", 10, "Board decision 12")
		for name in names:
			doc = frappe.get_doc("Employee Settlement", name)
			factor = 2 if name in names[:2] else 1
			self.assertAlmostEqual(self.amounts(doc)["eid"], before[name]["eid"] * factor, delta=2)
		frappe.get_doc("Employee Settlement", names[0]).submit()
		with self.assertRaisesRegex(frappe.ValidationError, "is not a draft"):
			bulk.start_eid_change([names[0]], "Increase by", 1, "Late")
		with patch.object(bulk, "IN_BACKGROUND_ABOVE", 0), patch.object(frappe, "enqueue") as enqueue:
			with self.assertRaisesRegex(frappe.ValidationError, "is not a draft"):
				bulk.start_eid_change(names, "Increase by", 1, "Late")
			with self.assertRaisesRegex(frappe.ValidationError, "by how many days"):
				bulk.start_eid_change(names[1:], "Increase by", 0, "Nothing")
			enqueue.assert_not_called()
			self.assertTrue(bulk.start_eid_change(names[1:], "Increase by", 1, "Many"))
			enqueue.assert_called_once()
		with self.set_user(fx.make_user("eid hr", "HR Manager", company=POSTED)):
			with self.assertRaises(frappe.PermissionError):
				bulk.start_yearly(POSTED, str(MONTH.end))
			with self.assertRaises(frappe.PermissionError):
				bulk.start_eid_change([names[1]], "Increase by", 1, "No right")
