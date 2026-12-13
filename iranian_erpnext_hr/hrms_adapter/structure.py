"""The Salary Structure and its assignments, which HRMS needs to exist. They hold no pay: the engine decides the amounts."""

import frappe

STRUCTURE_TITLE = "Iranian Payroll"


def structure_name(company):
	return f"{STRUCTURE_TITLE} - {frappe.get_cached_value('Company', company, 'abbr')}"


def ensure_structure(company):
	"""The company's structure without components, submitted."""
	name = structure_name(company)
	if not frappe.db.exists("Salary Structure", name):
		structure = frappe.get_doc(
			{
				"doctype": "Salary Structure",
				"company": company,
				"is_active": "Yes",
				"payroll_frequency": "Monthly",
				"currency": frappe.get_cached_value("Company", company, "default_currency"),
			}
		)
		structure.insert(set_name=name, ignore_permissions=True)
		structure.flags.ignore_permissions = True
		structure.submit()
	return name


def assign(employee, from_date):
	"""Assign the structure to an employee, with base 0, unless that is already done."""
	company = frappe.db.get_value("Employee", employee, "company")
	structure = ensure_structure(company)
	if existing := frappe.db.get_value(
		"Salary Structure Assignment",
		{"employee": employee, "salary_structure": structure, "docstatus": 1, "from_date": ("<=", from_date)},
	):
		return existing
	assignment = frappe.get_doc(
		{
			"doctype": "Salary Structure Assignment",
			"employee": employee,
			"salary_structure": structure,
			"company": company,
			"from_date": from_date,
			"base": 0,
			"currency": frappe.get_cached_value("Company", company, "default_currency"),
		}
	)
	assignment.insert(ignore_permissions=True)
	assignment.flags.ignore_permissions = True
	assignment.submit()
	return assignment.name
