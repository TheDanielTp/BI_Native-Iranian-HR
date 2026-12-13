"""Personnel file, sites, holidays, contracts and headcount."""

from datetime import timedelta

import frappe
from frappe.utils import add_days, getdate
from rahparvaz.localization.calendar import format_jalali, from_jalali
from rahparvaz.party_identity.checks import make_national_code

from iranian_erpnext_hr.payroll.month import PayrollMonth, months_later
from iranian_erpnext_hr.personnel import dates, employee, iban, reminders, terms
from iranian_erpnext_hr.tests import fixtures as fx
from iranian_erpnext_hr.tests.fixtures import made_up_iban, make_user

COMPANY, PARENT = "_Test Iranian Personnel", "_Test Personnel Parent"
START = PayrollMonth(1470, 1).start
PERSIAN = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


class PersonnelTestCase(fx.PayrollTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		fx.make_payroll_company(COMPANY, "_TPER")
		fx.make_payroll_company(PARENT, "_TPAR")
		fx.make_basis(COMPANY)
		cls.site = fx.make_site(COMPANY)

	def person(self, **values):
		return fx.make_employee(COMPANY, frappe.generate_hash(length=6), hire=False, values=values)

	def refused(self, message="", kind=frappe.ValidationError):
		return self.assertRaisesRegex(kind, message)


class TestEmployeeFile(PersonnelTestCase):
	def test_sheba(self):
		good = made_up_iban(7)
		spaced = " ".join(good[index : index + 4] for index in range(0, 26, 4)).lower()
		person = frappe.get_doc("Employee", self.person(iban=spaced))
		self.assertEqual(person.iban, good)
		self.assertEqual(iban.normalise(good[2:].translate(PERSIAN)), good)
		last = "0" if good[-1] != "0" else "1"
		for wrong in (good[:-1], good + "1", good[:-1] + last):
			person.reload()
			person.iban = wrong
			with self.refused("Sheba"):
				person.save()

	def test_national_code_of_a_family_member(self):
		good = make_national_code("123456789")
		row = {"relation": "Spouse", "person_name": "A", "from_date": START, "for_marriage": 1}
		name = self.person(ir_dependants=[{**row, "national_code": good.translate(PERSIAN)}])
		self.assertEqual(frappe.get_doc("Employee", name).ir_dependants[0].national_code, good)
		for wrong in ("1111111111", "123", good[:-1] + str((int(good[-1]) + 1) % 10)):
			with self.refused("national code"):
				self.person(ir_dependants=[{**row, "national_code": wrong}])

	def test_a_child_counts_until_eighteen(self):
		child = {"relation": "Child", "birth_date": from_jalali(1460, 5, 10), "for_child": 1}
		name = self.person(
			ir_dependants=[
				{**child, "person_name": "A"},
				{**child, "person_name": "B", "end_reason": "Disability"},
			]
		)
		first, second = frappe.get_doc("Employee", name).ir_dependants
		self.assertEqual(getdate(first.from_date), START)  # born before the employment
		self.assertEqual(format_jalali(first.to_date), "1478/05/09")
		self.assertEqual(first.end_reason, "Age 18")
		self.assertFalse(second.to_date)
		# born on the leap day: 30 Esfand 1403, and 1421 has none
		self.assertEqual(format_jalali(employee.day_before_adult(from_jalali(1403, 12, 30))), "1421/12/29")

	def test_family_roles(self):
		for wrong in (
			{"relation": "Father", "for_marriage": 1, "from_date": START},
			{"relation": "Spouse", "for_child": 1, "from_date": START},
			{"relation": "Spouse", "for_marriage": 1},
			{"relation": "Child", "for_child": 1, "from_date": START},
			{"relation": "Spouse", "for_marriage": 1, "from_date": START, "to_date": add_days(START, -1)},
		):
			with self.subTest(wrong), self.refused():
				self.person(ir_dependants=[{"person_name": "A", **wrong}])

	def test_statuses_do_not_overlap(self):
		person = frappe.get_doc("Employee", self.person())
		person.append("ir_insurance_periods", {"status": "Retired", "from_date": START})
		with self.refused("overlap"):
			person.save()
		person.reload()
		person.append("ir_insurance_periods", {"status": "Retired", "from_date": START})
		person.ir_insurance_periods[0].to_date = add_days(START, -1)
		person.save()
		person.ir_tax_periods[0].to_date = add_days(START, 3)
		with self.refused("Jalali month"):
			person.save()

	def test_a_person_with_a_contract_stays_in_the_company(self):
		name = self.person()
		fx.make_contract(name)
		person = frappe.get_doc("Employee", name)
		person.company = PARENT
		with self.refused("new employee"):
			person.save()


class TestSites(PersonnelTestCase):
	def test_records_belong_to_one_company(self):
		other = fx.make_site(PARENT)
		workshop = frappe.db.get_value("Payroll Site", other, "workshop")
		with self.refused("does not belong"):
			fx.make_site(COMPANY, "Wrong", workshop=workshop)
		with self.refused("does not belong"):
			fx.make_contract(self.person(), site=other)
		group = frappe.db.get_value("Cost Center", {"company": COMPANY, "is_group": 1})
		with self.refused("group"):
			fx.make_site(COMPANY, "Wrong", cost_center=group)

	def workshop(self, number):
		return frappe.get_doc(
			{
				"doctype": "Insurance Workshop",
				"title": f"Workshop {number}",
				"company": COMPANY,
				"workshop_code": f"۰۰۰{number}",
			}
		).insert()

	def test_a_contract_row_is_of_the_same_workshop(self):
		first, second = self.workshop(1), self.workshop(2)
		self.assertEqual(first.workshop_code, "0001")
		row = frappe.get_doc(
			{
				"doctype": "Insurance Contract Row",
				"workshop": first.name,
				"row_number": "۰۰۱",
				"to_date": add_days(START, -1),
			}
		).insert()
		self.assertEqual((row.row_number, row.company), ("001", COMPANY))
		with self.refused("another workshop"):
			fx.make_site(COMPANY, "Row", workshop=second.name, contract_row=row.name)
		fx.make_site(COMPANY, "Row", workshop=first.name, contract_row=row.name)
		self.assertEqual([entry.document for entry in dates.uncleared(COMPANY, START)], [row.name])
		row.clearance_status = "Issued"
		with self.refused("number and date"):
			row.save()
		second.workshop_code = "0001"
		with self.refused("already"):
			second.save()

	def test_a_closed_site_takes_nobody(self):
		closed = fx.make_site(COMPANY, "Closed", to_date=add_days(START, -1))
		with self.refused("closed"):
			fx.make_contract(self.person(), site=closed)

	def test_holiday_lists(self):
		def holiday(day, title, **values):
			return {"holiday_date": from_jalali(1470, 6, day), "title": title, "kind": "Announced", **values}

		calendar = frappe.get_doc(
			{
				"doctype": "Official Holiday Calendar",
				"year": 1470,
				"holidays": [
					holiday(1, "Whole Country", for_workers=1),
					holiday(3, "One Province", for_workers=1, province="تهران"),
					holiday(4, "Offices", for_workers=0),
				],
				"lists": [
					{"title": "_Test Tehran", "province": "تهران", "rest_day": "Friday"},
					{"title": "_Test Elsewhere", "rest_day": "Friday", "second_rest_day": "Thursday"},
				],
			}
		)
		calendar.insert()
		calendar.add_fixed_holidays()
		calendar.save()

		def days(index):
			rows = frappe.get_doc("Holiday List", calendar.lists[index].holiday_list).holidays
			return {row.description for row in rows if not row.weekly_off}, sum(
				row.weekly_off for row in rows
			)

		(tehran, tehran_rest), (elsewhere, elsewhere_rest) = days(0), days(1)
		self.assertTrue({"Whole Country", "One Province", "روز طبیعت"} <= tehran, tehran)
		self.assertNotIn("Offices", tehran)
		self.assertNotIn("One Province", elsewhere)
		self.assertIn(tehran_rest, (52, 53))
		self.assertIn(elsewhere_rest, (104, 105, 106))
		# a correction during the year reaches the same list
		calendar.holidays = [row for row in calendar.holidays if row.title != "One Province"]
		calendar.save()
		self.assertNotIn("One Province", days(0)[0])


class TestContracts(PersonnelTestCase):
	def test_term_and_hours(self):
		person = self.person()
		for wrong, message in (
			({"term": "Fixed Term"}, "end date"),
			({"from_date": add_days(START, -1)}, "date of joining"),
			({"kind": "Part Time"}, "weekly hours"),
			({"kind": "Part Time", "weekly_hours": 44}, "weekly hours"),
			({"weekly_hours": 45}, "at most 44"),
		):
			with self.subTest(wrong), self.refused(message):
				fx.make_contract(person, submit=False, **wrong)
		hard = self.person(ir_hard_job_periods=[{"from_date": START}])
		with self.refused("at most 36"):
			fx.make_contract(hard, submit=False, weekly_hours=44)

	def test_probation(self):
		person = self.person()
		self.assertEqual(format_jalali(months_later(from_jalali(1470, 6, 31), 1)), "1470/07/29")
		for skilled, months in ((0, 1), (1, 3)):
			last = months_later(START, months)
			fx.make_contract(person, submit=False, skilled=skilled, probation_until=last)
			with self.refused("probation"):
				fx.make_contract(
					person, submit=False, skilled=skilled, probation_until=last + timedelta(days=1)
				)

	def test_one_contract_at_a_time_and_renewal(self):
		person = self.person()
		last = PayrollMonth(1470, 12).end
		first = fx.make_contract(person, term="Fixed Term", to_date=last, weekly_hours=44)
		with self.refused("same period"):
			fx.make_contract(person, from_date=last)
		renewal = frappe.get_attr(
			"iranian_erpnext_hr.iranian_erpnext_hr.doctype.employment_contract.employment_contract.make_renewal"
		)(first.name)
		self.assertEqual((renewal.renews, getdate(renewal.from_date)), (first.name, last + timedelta(days=1)))
		renewal.to_date = PayrollMonth(1471, 12).end
		renewal.insert().submit()
		self.assertEqual(terms.contract_on(person, last).name, first.name)
		self.assertEqual(terms.contract_on(person, last + timedelta(days=1)).name, renewal.name)
		with self.refused("day after"):
			fx.make_contract(person, from_date=PayrollMonth(1472, 2).start, renews=renewal.name)


class TestHeadcount(PersonnelTestCase):
	def approval(self, *rows, **values):
		return frappe.get_doc(
			{
				"doctype": "Headcount Approval",
				"company": COMPANY,
				"year": 1470,
				"approving_company": PARENT,
				"approved_on": START,
				"rows": list(rows),
				**values,
			}
		).insert()

	def control(self, value):
		frappe.db.set_value("Payroll Company Settings", COMPANY, "headcount_control", value)

	def hire(self, **values):
		frappe.clear_messages()
		contract = fx.make_contract(self.person(), **values)
		return contract, " ".join(str(entry.get("message")) for entry in frappe.get_message_log())

	def test_off_warn_refuse(self):
		self.approval({"number": 1}).submit()
		self.control("Refuse")
		self.hire()
		with self.refused("1 people are approved, and this contract makes it 2"):
			self.hire()
		self.control("Warn")
		contract, messages = self.hire()
		self.assertEqual(contract.docstatus, 1)
		self.assertIn("makes it 2", messages)
		self.control("Off")
		contract, messages = self.hire()
		self.assertEqual(contract.docstatus, 1)
		self.assertNotIn("approved", messages)

	def test_without_an_approval(self):
		self.control("Refuse")
		with self.refused("no submitted Headcount Approval"):
			self.hire()

	def test_every_row_that_covers_the_contract_counts(self):
		line = fx.make_site(COMPANY, "Line")
		part_time = {"kind": "Part Time", "weekly_hours": 20}
		self.approval(
			{"number": 3}, {"site": line, "number": 1}, {"contract_kind": "Part Time", "number": 1}
		).submit()
		self.control("Refuse")
		for values, row in (({"site": line}, "row 2"), (part_time, "row 3"), ({}, "row 1")):
			self.hire(**values)
			with self.subTest(row), self.refused(row):
				self.hire(**values)
		self.hire(kind="Board Member")  # not staff

	def test_renewals_and_people_who_left_do_not_count(self):
		self.approval({"number": 1}).submit()
		self.control("Refuse")
		last = PayrollMonth(1470, 6).end
		first, _messages = self.hire(term="Fixed Term", to_date=last)
		# the place is free after the last day, so one of the two can have it
		replacement, _messages = self.hire_on(last + timedelta(days=1))
		fx.make_contract(first.employee, from_date=last + timedelta(days=1), renews=first.name)
		self.assertEqual(replacement.docstatus, 1)

	def hire_on(self, day):
		return fx.make_contract(self.person(), from_date=day), None

	def test_the_latest_approval_counts(self):
		self.approval({"number": 5}).submit()
		self.approval({"number": 0}, approved_on=add_days(START, 5)).submit()
		self.control("Refuse")
		with self.refused("0 people"):
			self.hire()

	def test_only_the_approving_company_submits(self):
		stranger_company = fx.make_payroll_company("_Test Personnel Stranger", "_TPST")
		roles = ("HR Manager", "Group HR Viewer")
		owner = make_user("headcount parent", "Group HR Viewer", company=PARENT)
		subject = make_user("headcount subject", *roles, company=COMPANY)
		stranger = make_user("headcount stranger", *roles, company=stranger_company)
		with self.set_user(subject):
			approval = self.approval({"number": 2})
			with self.refused("Only a user of", frappe.PermissionError):
				approval.submit()
		with self.set_user(stranger):
			self.assertFalse(frappe.get_list("Headcount Approval", pluck="name"))
			self.assertFalse(frappe.get_doc("Headcount Approval", approval.name).has_permission("read"))
		with self.set_user(owner):
			self.assertEqual(frappe.get_list("Headcount Approval", pluck="name"), [approval.name])
			frappe.get_doc("Headcount Approval", approval.name).submit()


class TestDates(PersonnelTestCase):
	def test_what_ends_and_what_is_missing(self):
		today = PayrollMonth(1470, 2).start
		ending = self.person()
		contract = fx.make_contract(
			ending,
			term="Fixed Term",
			to_date=add_days(today, 40),
			skilled=1,
			probation_until=add_days(today, 20),
		)
		fx.make_order(ending)
		child = {
			"relation": "Child",
			"person_name": "Child A",
			"birth_date": from_jalali(1455, 1, 1),
			"for_child": 1,
			"to_date": add_days(today, 10),
		}
		parent = fx.make_employee(COMPANY, "parent", values={"ir_dependants": [child]})
		new = self.person()
		gone = fx.make_employee(COMPANY, "gone", left=add_days(today, -5))
		frappe.db.set_value("Employee", gone, "status", "Active")
		people = [ending, parent, new, gone]

		def coming():
			return {(row.kind, row.employee) for row in dates.coming(people, today, add_days(today, 60))}

		def missing(day):
			return {(row.kind, row.employee) for row in dates.missing(people, day)}

		self.assertEqual(
			coming(),
			{(dates.CONTRACT_ENDS, ending), (dates.PROBATION_ENDS, ending), (dates.CHILD_ENDS, parent)},
		)
		self.assertEqual(missing(today), {(dates.NO_ORDER, new), (dates.HAS_LEFT, gone)})
		self.assertIn((dates.NO_CONTRACT, ending), missing(add_days(today, 41)))
		# a renewal answers the reminder
		fx.make_contract(ending, from_date=add_days(today, 41), renews=contract.name)
		self.assertNotIn((dates.CONTRACT_ENDS, ending), coming())

	def test_reminders_reach_hr_of_the_company_once_per_stage(self):
		mine = make_user("reminded", "HR User", company=COMPANY)
		theirs = make_user("not reminded", "HR User", company=PARENT)
		last = PayrollMonth(1470, 6).end
		contract = fx.make_contract(self.person(), term="Fixed Term", to_date=last)

		def count(user):
			return frappe.db.count("Notification Log", {"for_user": user, "document_name": contract.name})

		for days_before, expected in ((61, 0), (60, 1), (59, 1), (45, 1), (30, 2), (1, 2)):
			reminders.send(add_days(last, -days_before))
			self.assertEqual((count(mine), count(theirs)), (expected, 0), days_before)

	def test_the_report_respects_permissions(self):
		execute = frappe.get_attr(
			"iranian_erpnext_hr.iranian_erpnext_hr.report.contracts_and_dates.contracts_and_dates.execute"
		)
		user = make_user("report reader", "HR User", company=COMPANY)
		joined = add_days(getdate(), -1)
		mine = fx.make_employee(COMPANY, "reported", joined=joined, hire=False)
		fx.make_employee(PARENT, "not reported", joined=joined, hire=False)
		with self.set_user(user):
			_columns, rows = execute({"company": COMPANY})
			with self.assertRaises(frappe.PermissionError):
				execute({"company": PARENT})
		self.assertEqual([row.employee for row in rows], [mine])
