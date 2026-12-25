"""Change requests and the self-service page (design 15.6, part 7b)."""

import json

import frappe
from rahparvaz.localization.calendar import from_jalali
from rahparvaz.party_identity.checks import make_national_code

from iranian_erpnext_hr.personnel import change_request, self_service
from iranian_erpnext_hr.tests import fixtures as fx
from iranian_erpnext_hr.tests.fixtures import made_up_iban, make_user
from iranian_erpnext_hr.tests.test_personnel import COMPANY, PersonnelTestCase

REQUEST = "Employee Change Request"
POSTAL = "1345678912"


class RequestTestCase(PersonnelTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.hr_user = make_user("request hr user", "HR User", company=COMPANY)
		cls.payroll_manager = make_user("request payroll manager", "Payroll Manager", company=COMPANY)

	def worker(self, name="request worker", **values):
		user = make_user(name, "Employee")
		return user, fx.make_employee(COMPANY, name, user=user, values=values)

	def request(self, employee, submit_as=None, **values):
		doc = frappe.get_doc({"doctype": REQUEST, "employee": employee, **values}).insert()
		if submit_as:
			with self.set_user(submit_as):
				doc = frappe.get_doc(REQUEST, doc.name)
				doc.submit()
		return doc


class TestChangeRequest(RequestTestCase):
	def test_the_employee_asks_and_hr_approves(self):
		spouse = {"relation": "Spouse", "person_name": "_Test A", "from_date": from_jalali(1460, 1, 1)}
		user, person = self.worker(ir_dependants=[spouse])
		child = make_national_code(123456789)
		with self.set_user(user):
			doc = self.request(
				person,
				current_address="_Test street 2",
				postal_code=POSTAL,
				cell_number="۰۹۱۲۱۲۳۴۵۶۷",
				members=[
					{
						"action": "Add",
						"relation": "Child",
						"person_name": "_Test B",
						"national_code": child,
						"birth_date": from_jalali(1470, 3, 1),
					},
					{
						"action": "Set Last Day",
						"relation": "Spouse",
						"person_name": "_Test A",
						"to_date": from_jalali(1470, 5, 31),
						"end_reason": "Divorce",
					},
				],
			)
			self.assertEqual(doc.status, "Requested")
			self.assertEqual(doc.cell_number, "09121234567")
			self.assertFalse(frappe.has_permission(REQUEST, "submit", doc))
		with self.set_user(self.hr_user):
			doc = frappe.get_doc(REQUEST, doc.name)
			doc.members[0].for_child = 1
			doc.submit()
		self.assertEqual((doc.status, doc.decided_by), ("Approved", self.hr_user))
		employee = frappe.get_doc("Employee", person)
		self.assertEqual(
			(employee.current_address, employee.ir_postal_code, employee.cell_number),
			("_Test street 2", POSTAL, "09121234567"),
		)
		rows = {row.person_name: row for row in employee.ir_dependants}
		self.assertEqual(
			(str(rows["_Test A"].to_date), rows["_Test A"].end_reason),
			(str(from_jalali(1470, 5, 31)), "Divorce"),
		)
		self.assertTrue(rows["_Test B"].for_child)
		self.assertIn("current_address", json.loads(doc.previous))
		with self.refused("not cancelled"):
			doc.cancel()

	def test_what_is_refused(self):
		user, person = self.worker(cell_number="09120000000")
		with self.set_user(user):
			with self.refused("changes nothing"):
				self.request(person)
			with self.refused("Sheba"):
				self.request(person, iban="IR000000000000000000000000")
			with self.refused("already"):
				self.request(person, cell_number="09120000000")
			with self.refused("mobile"):
				self.request(person, cell_number="0912")
			with self.refused("postal code"):
				self.request(person, postal_code="0000000000")
			with self.refused("not one"):
				self.request(
					person,
					members=[
						{
							"action": "Set Last Day",
							"relation": "Spouse",
							"person_name": "_Test X",
							"to_date": from_jalali(1470, 5, 31),
							"end_reason": "Death",
						}
					],
				)
			with self.refused("last day"):
				self.request(
					person,
					members=[{"action": "Set Last Day", "relation": "Spouse", "person_name": "_Test X"}],
				)

	def test_a_new_sheba_needs_the_payroll_manager(self):
		user, person = self.worker()
		sheba = made_up_iban(42)
		with self.set_user(user):
			doc = self.request(person, iban=" ".join(sheba[i : i + 4] for i in range(0, 26, 4)).lower())
		self.assertEqual(doc.iban, sheba)
		with self.set_user(self.hr_user):
			with self.refused("Payroll Manager"):
				frappe.get_doc(REQUEST, doc.name).submit()
		with self.set_user(self.payroll_manager):
			frappe.get_doc(REQUEST, doc.name).submit()
		self.assertEqual(frappe.db.get_value("Employee", person, "iban"), sheba)

	def test_rejected_and_nobody_decides_their_own(self):
		user, person = self.worker()
		with self.set_user(user):
			doc = self.request(person, current_address="_Test street 3")
		with self.set_user(self.hr_user):
			with self.refused("why"):
				change_request.reject(doc.name, " ")
			change_request.reject(doc.name, "_Test no proof")
		doc.reload()
		self.assertEqual((doc.status, doc.docstatus), ("Rejected", 1))
		self.assertFalse(frappe.db.get_value("Employee", person, "current_address"))
		doc.cancel()
		hr_person = fx.make_employee(COMPANY, "request hr person", user=self.hr_user)
		own = self.request(hr_person, current_address="_Test street 4")
		with self.set_user(self.hr_user):
			with self.refused("their own"):
				frappe.get_doc(REQUEST, own.name).submit()


class TestSelfService(RequestTestCase):
	def test_each_sees_their_own(self):
		user, person = self.worker()
		other_user, colleague = self.worker("request colleague")
		with self.set_user(user):
			mine = self.request(person, current_address="_Test street 5")
			with self.refused(kind=frappe.PermissionError):
				self.request(colleague, current_address="_Test street 6")
		with self.set_user(other_user):
			self.request(colleague, current_address="_Test street 7")
		with self.set_user(user):
			self.assertEqual(frappe.get_list(REQUEST, pluck="name"), [mine.name])
			page = self_service.overview()
			self.assertEqual(page["employee"]["name"], person)
			self.assertEqual([row["name"] for row in page["requests"]], [mine.name])
			self.assertTrue(frappe.has_permission("Hourly Leave", "create"))
			self.assertFalse(frappe.has_permission("Hourly Leave", "submit"))
		with self.set_user(self.hr_user):
			self.assertEqual(
				len(frappe.get_list(REQUEST, filters={"employee": ("in", [person, colleague])})), 2
			)
		with self.set_user(make_user("request nobody", "Employee")):
			with self.refused("not linked"):
				self_service.overview()

	def test_the_tile_leads_each_to_their_own(self):
		from iranian_erpnext_hr.apps_screen import has_app_permission
		from iranian_erpnext_hr.www.iranian_hr import landing

		user, _person = self.worker("request tile worker")
		accounts = make_user("request accounts", "Accounts User")
		for who, place, tile in (
			(user, "/desk/self-service", True),
			(self.hr_user, "/desk/iranian-hr", True),
			(accounts, "/desk", False),
			("Guest", "/login?redirect-to=/iranian-hr", False),
		):
			with self.set_user(who):
				self.assertEqual((landing(), has_app_permission()), (place, tile), who)
