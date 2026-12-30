"""Make employees, contracts and orders from the rows of the workbook. Every row is tried, so that all mistakes are listed."""

from collections import Counter

import frappe
from frappe import _
from frappe.utils import getdate
from rahparvaz.cheque.opening import parse_date

from iranian_erpnext_hr.payroll.month import PayrollMonth
from iranian_erpnext_hr.personnel import END, NO_TERMS, terms, workbook
from iranian_erpnext_hr.problems import attempt
from iranian_erpnext_hr.setup.permissions import PAY_FIELDS

NUMBERS = ("Int", "Float", "Currency", "Percent")
# sheets that fill a table of the employee, and what tells its rows apart
TABLES = {
	workbook.FAMILY: ("ir_dependants", ("relation", "person_name")),
	workbook.GROUP_SERVICE: ("ir_group_service", ("company_name", "from_date")),
}


class Importer:
	def __init__(self, company, sheets):
		self.company, self.sheets = company, sheets
		self.abbr = frappe.get_cached_value("Company", company, "abbr")
		self.problems = []
		self.saved = []  # (doctype, name)
		self.failed = set()  # numbers of employees whose later rows would only repeat the same problem

	def run(self):
		tables = {sheet: self.grouped(sheet) for sheet in TABLES}
		people = self.grouped(workbook.PERSON)
		for number, rows in people.items():
			for line, _values in rows[1:]:
				self.problem(workbook.PERSON, line, number, _("The employee number is listed twice."))
			self.step(workbook.PERSON, rows[0], lambda row=rows[0]: self.save_person(row[1], tables))
		known = set(people)
		for sheet, groups in tables.items():
			for number, rows in groups.items():
				if number not in known:
					known.add(number)
					self.step(
						sheet,
						rows[0],
						lambda number=number: self.save_person({workbook.NUMBER: number}, tables),
					)
		contracts = self.rows(workbook.CONTRACTS)
		for row in sorted(contracts, key=lambda row: getdate(row[1]["from_date"])):
			self.step(workbook.CONTRACTS, row, lambda row=row: self.save_contract(row[1]))
		self.items = self.grouped(workbook.ORDER_ITEMS)
		for row in sorted(self.rows(workbook.ORDERS), key=lambda row: order_key(row[1])):
			self.step(workbook.ORDERS, row, lambda row=row: self.save_order(row[1]))
		for rows in self.items.values():
			for line, values in rows:
				self.problem(
					workbook.ORDER_ITEMS,
					line,
					values[workbook.NUMBER],
					_("There is no order in this file with the same employee number and date."),
				)
		# what payroll brings from the system before; HR has no right to it and leaves the sheets empty
		for sheet in (workbook.PLANS, workbook.OPENINGS):
			for row in self.rows(sheet):
				self.step(sheet, row, lambda row=row, sheet=sheet: self.save_payroll(sheet, row[1]))

	def counts(self):
		return Counter(doctype for doctype, _name in self.saved)

	# ---- rows

	def problem(self, sheet, line, number, message):
		if number not in self.failed:
			self.problems.append(_("{0}, row {1}: {2}").format(_(sheet.title), line, message))

	def step(self, sheet, row, function):
		line, values = row
		number = values[workbook.NUMBER]
		if number in self.failed:
			return
		saved, problem = attempt(function)
		if problem:
			self.problem(sheet, line, number, problem)
			self.failed.add(number)
		else:
			self.saved.append((saved.doctype, saved.name))

	def rows(self, sheet):
		"""The rows with their values as the fields need them."""
		fields = {name: field for name, _label, field in sheet.columns()}
		result = []
		for line, cells in self.sheets[sheet]:
			number = workbook.as_text(cells.get(workbook.NUMBER, ""))
			values, wrong = {workbook.NUMBER: number}, []
			for name in (workbook.NUMBER, *sheet.required):
				if name not in cells:
					wrong.append(_("{0} is empty.").format(_(fields[name].label)))
			for name, cell in cells.items():
				if name == workbook.NUMBER:
					continue
				try:
					values[name] = self.value(fields[name], cell)
				except ValueError as error:
					wrong.append(f"{_(fields[name].label)}: {error}")
			if wrong:
				self.problem(sheet, line, None, " ".join(wrong))
				self.failed.add(number)
			else:
				result.append((line, values))
		return result

	def grouped(self, sheet):
		groups = {}
		for line, values in self.rows(sheet):
			groups.setdefault(values[workbook.NUMBER], []).append((line, values))
		return groups

	def value(self, field, cell):
		if field.fieldtype == "Date":
			return parse_date(cell)
		if field.fieldtype == "Check":
			return workbook.as_bool(cell)
		if field.fieldtype in NUMBERS:
			return workbook.as_number(cell)
		if field.fieldtype == "Select":
			return self.option(workbook.options_of(field), cell)
		if field.fieldtype == "Link":
			return self.record(field.options, workbook.as_text(cell))
		return workbook.as_text(cell)

	def option(self, options, cell):
		for option in options:
			if workbook.plain(cell) in workbook.spellings(option):
				return option
		raise ValueError(_("{0} is not possible. Possible are: {1}").format(cell, ", ".join(map(_, options))))

	def record(self, doctype, text):
		"""The name of the record, with or without the company's abbreviation, or its translation."""
		for name in (text, f"{text} - {self.abbr}"):
			if frappe.db.exists(doctype, name):
				return name
		meta = frappe.get_meta(doctype)
		if meta.title_field and meta.has_field("company"):  # named by a number, found by its title
			if name := frappe.db.get_value(doctype, {meta.title_field: text, "company": self.company}):
				return name
		if doctype in ("Gender", "Country"):
			for name in frappe.get_all(doctype, pluck="name"):
				if workbook.plain(text) in workbook.spellings(name):
					return name
		raise ValueError(_("{0} {1} does not exist.").format(_(doctype), text))

	# ---- documents

	def employee(self, number):
		name = frappe.db.get_value("Employee", {"employee_number": number, "company": self.company})
		if not name:
			frappe.throw(_("{0} has no employee with the number {1}.").format(self.company, number))
		return name

	def save_person(self, values, tables):
		number = values[workbook.NUMBER]
		name = frappe.db.get_value("Employee", {"employee_number": number, "company": self.company})
		if name:
			person = frappe.get_doc("Employee", name)
		elif len(values) == 1:
			self.employee(number)  # says what is missing
		else:
			person = frappe.new_doc(
				"Employee", company=self.company, status="Active", create_user_permission=0
			)
		if hidden := [field for field in PAY_FIELDS if field in values]:
			if 1 not in person.meta.get_permlevel_access("write"):
				frappe.throw(
					_("You may not enter {0}. Leave the column empty; payroll enters it.").format(
						", ".join(_(person.meta.get_label(field)) for field in hidden)
					)
				)
		insurance, tax = values.pop("insurance_status", None), values.pop("tax_status", None)
		person.update(values)
		if insurance and not person.ir_insurance_periods:
			person.append("ir_insurance_periods", {"status": insurance, "from_date": person.date_of_joining})
		if tax and not person.ir_tax_periods:
			start = PayrollMonth.of(person.date_of_joining).start if person.date_of_joining else None
			person.append("ir_tax_periods", {"status": tax, "from_date": start})
		for sheet, (table, keys) in TABLES.items():
			for _line, member in tables[sheet].get(number, ()):
				member = {key: value for key, value in member.items() if key != workbook.NUMBER}
				known = [
					row
					for row in person.get(table)
					if all(str(row.get(key)) == str(member[key]) for key in keys)
				]
				known[0].update(member) if known else person.append(table, member)
		return person.save()

	def save_contract(self, values):
		values["employee"] = self.employee(values.pop(workbook.NUMBER))
		return frappe.new_doc(terms.CONTRACT).update(values).insert().submit()

	def save_order(self, values):
		number = values.pop(workbook.NUMBER)
		employee = self.employee(number)
		day = values.get("last_day") if values["kind"] == END else values.get("effective_from")
		if not day:
			frappe.throw(_("The order has no date."))
		contract = terms.contract_on(employee, getdate(day))
		if not contract:
			frappe.throw(_("There is no contract on the date of the order."))
		order = frappe.new_doc(terms.ORDER)
		order.flags.made_in_bulk = True
		order.update({**values, "employee": employee, "contract": contract.name})
		order.issued_on = values.get("issued_on") or day
		for field in ("site", "department", "designation", "staff_category"):
			if not order.get(field) and order.kind not in NO_TERMS:
				order.set(field, frappe.db.get_value(terms.CONTRACT, contract.name, field))
		rest = []
		for line, item in self.items.get(number, []):
			if getdate(item["effective_from"]) == getdate(day) and order.kind not in NO_TERMS:
				order.append("items", {key: item[key] for key in ("salary_component", "unit", "amount")})
			else:
				rest.append((line, item))
		self.items[number] = rest
		return order.insert().submit()

	def save_payroll(self, sheet, values):
		values["employee"] = self.employee(values.pop(workbook.NUMBER))
		return frappe.new_doc(sheet.doctype).update(values).insert().submit()


def order_key(values):
	return getdate(values.get("effective_from") or values.get("last_day") or terms.NEVER)
