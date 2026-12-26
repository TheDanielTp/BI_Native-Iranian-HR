"""The workbook for entering many people: its sheets and columns, an empty template, and reading a filled one.

Headings and options can be written in Persian or in English, dates as Jalali or Excel dates, and numbers with Persian digits.
"""

from dataclasses import dataclass
from io import BytesIO

import frappe
from frappe import _
from frappe.utils import cint

NUMBER = "employee_number"


@dataclass(frozen=True)
class Sheet:
	title: str
	doctype: str
	fields: tuple[str, ...]
	required: tuple[str, ...] = ()

	def columns(self):
		"""``[(fieldname, label, DocField)]``, with the employee number first."""
		person = frappe.get_meta("Employee").get_field(NUMBER)
		meta = frappe.get_meta(self.doctype)
		result = [(NUMBER, person.label, person)]
		for name in self.fields:
			field = FIELDS_ELSEWHERE[name]() if name in FIELDS_ELSEWHERE else meta.get_field(name)
			result.append((name, field.label, field))
		return result


# columns whose field is in another document type. A new person has one status; later ones are entered in the personnel file
FIELDS_ELSEWHERE = {
	"insurance_status": lambda: frappe.get_meta("Employee Insurance Period").get_field("status"),
	"tax_status": lambda: frappe.get_meta("Employee Tax Period").get_field("status"),
	"effective_from": lambda: frappe.get_meta("Personnel Order").get_field("effective_from"),
}

PERSON = Sheet(
	"Employees",
	"Employee",
	(
		"first_name",
		"last_name",
		"gender",
		"date_of_birth",
		"date_of_joining",
		"ir_national_code",
		"ir_father_name",
		"ir_certificate_number",
		"ir_certificate_place",
		"ir_nationality",
		"ir_education",
		"ir_military_status",
		"ir_insurance_number",
		"ir_sso_job_title",
		"ir_sso_job_code",
		"insurance_status",
		"tax_status",
		"cell_number",
		"current_address",
		"ir_postal_code",
		"bank_name",
		"iban",
	),
)
FAMILY = Sheet(
	"Family",
	"Employee Dependant",
	(
		"relation",
		"person_name",
		"national_code",
		"birth_date",
		"from_date",
		"to_date",
		"end_reason",
		"for_marriage",
		"for_child",
	),
	("relation", "person_name"),
)
GROUP_SERVICE = Sheet(
	"Service in the Group",
	"Employee Group Service",
	("company_name", "from_date", "to_date", "unpaid_days", "severance_settled", "document"),
	("company_name", "from_date", "to_date"),
)
CONTRACTS = Sheet(
	"Contracts",
	"Employment Contract",
	(
		"contract_number",
		"kind",
		"term",
		"from_date",
		"to_date",
		"skilled",
		"probation_until",
		"site",
		"department",
		"designation",
		"staff_category",
		"weekly_hours",
		"rest_day",
		"notice_days",
		"duties",
	),
	("kind", "from_date"),
)
ORDERS = Sheet(
	"Personnel Orders",
	"Personnel Order",
	(
		"kind",
		"order_number",
		"issued_on",
		"effective_from",
		"last_day",
		"site",
		"department",
		"designation",
		"grade",
		"job_group",
		"staff_category",
		"wage",
		"seniority",
		"reason",
	),
	("kind",),
)
ORDER_ITEMS = Sheet(
	"Pay Items",
	"Personnel Order Item",
	("effective_from", "salary_component", "unit", "amount"),
	("effective_from", "salary_component", "unit", "amount"),
)
PLANS = Sheet(
	"Deduction Plans",
	"Payroll Deduction Plan",
	(
		"deduction_type",
		"reference_number",
		"guarantor",
		"from_date",
		"to_date",
		"amount_rule",
		"amount",
		"percent",
		"percent_of",
		"employer_rule",
		"employer_amount",
		"employer_percent",
		"total",
		"instalments",
		"remainder_in",
		"repaid_before",
		"paid_on",
		"cap_reason",
		"note",
	),
	("deduction_type", "from_date"),
)
OPENINGS = Sheet(
	"Opening Balances",
	"Payroll Opening Balance",
	("from_date", "tax_months", "taxable", "tax", "eid_exempt", "non_cash_exempt", "rounding", "basis"),
	("from_date",),
)
SHEETS = (PERSON, FAMILY, GROUP_SERVICE, CONTRACTS, ORDERS, ORDER_ITEMS, PLANS, OPENINGS)


def spellings(text):
	"""How a label or an option can be written."""
	return {plain(value) for value in (text, _(text), _(text, "fa"), _(text, "en"))}


def plain(value):
	"""For comparing: without the differences nobody sees (Arabic letters, half spaces, capitals)."""
	text = str(value or "").replace("ي", "ی").replace("ك", "ک").replace("‌", " ")
	return " ".join(text.split()).casefold()


def template():
	from openpyxl import Workbook
	from openpyxl.styles import Font
	from openpyxl.utils import get_column_letter
	from openpyxl.worksheet.datavalidation import DataValidation

	book = Workbook()
	book.remove(book.active)
	for sheet in SHEETS:
		page = book.create_sheet(_(sheet.title)[:31])
		page.sheet_view.rightToLeft = frappe.local.lang in ("fa", "ar")
		page.freeze_panes = "B2"
		for index, (_name, label, field) in enumerate(sheet.columns(), 1):
			cell = page.cell(1, index, _(label))
			cell.font = Font(bold=True)
			letter = get_column_letter(index)
			page.column_dimensions[letter].width = max(14, len(_(label)) + 3)
			options = [_(option) for option in options_of(field)]
			listed = ",".join(options)
			if options and len(listed) < 250 and not any("," in option for option in options):
				choice = DataValidation(type="list", formula1=f'"{listed}"', allow_blank=True)
				page.add_data_validation(choice)
				choice.add(f"{letter}2:{letter}2000")
			elif field.fieldtype == "Data":
				for row in range(2, 502):  # keeps leading zeros of codes and numbers
					page.cell(row, index).number_format = "@"
	stream = BytesIO()
	book.save(stream)
	return stream.getvalue()


def options_of(field):
	if field.fieldtype == "Check":
		return ["Yes", "No"]
	return (
		[option for option in (field.options or "").split("\n") if option]
		if field.fieldtype == "Select"
		else []
	)


def read(content):
	"""Sheet -> ``[(row number, {fieldname: cell})]`` for the rows that are not empty."""
	from openpyxl import load_workbook

	try:
		book = load_workbook(BytesIO(content), read_only=True, data_only=True)
	except Exception:
		frappe.throw(_("The file is not an Excel workbook (.xlsx)."))
	pages = {plain(page.title): page for page in book.worksheets}
	result = {}
	for sheet in SHEETS:
		page = next((pages[name] for name in spellings(sheet.title) if name in pages), None)
		result[sheet] = read_page(sheet, page) if page else []
	if not any(result.values()):
		frappe.throw(_("The file has no rows. Use the sheets of the template."))
	return result


def read_page(sheet, page):
	lines = page.iter_rows(values_only=True)
	known = {}
	for name, label, _field in sheet.columns():
		known.update(dict.fromkeys(spellings(label), name))
	headings = []
	for heading in next(lines, ()):
		if heading is not None and plain(heading) not in known:
			frappe.throw(_("The sheet {0} has an unknown column: {1}").format(page.title, heading))
		headings.append(known.get(plain(heading)) if heading is not None else None)
	if len(set(filter(None, headings))) != len(list(filter(None, headings))):
		frappe.throw(_("The sheet {0} has a column twice.").format(page.title))
	rows = []
	for number, line in enumerate(lines, 2):
		cells = {
			name: cell for name, cell in zip(headings, line, strict=False) if name and cell not in (None, "")
		}
		if cells:
			rows.append((number, cells))
	return rows


def as_bool(value):
	if plain(value) in spellings("Yes") | {"1", "true", "۱", "بلی", "بله"}:
		return 1
	if plain(value) in spellings("No") | {"0", "false", "۰", "خیر"}:
		return 0
	raise ValueError(_("{0} is neither Yes nor No.").format(value))


def western(value):
	"""With Western digits and decimal point."""
	return str(value).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫", "01234567890123456789."))


def as_number(value):
	if isinstance(value, int | float) and not isinstance(value, bool):
		return value
	text = western(value).replace(",", "").replace("٬", "").replace(" ", "")
	try:
		return float(text) if "." in text else int(text)
	except ValueError:
		raise ValueError(_("{0} is not a number.").format(value)) from None


def as_text(value):
	"""A code typed as a number stays without the decimals that Excel adds."""
	return str(cint(value)) if isinstance(value, float) and value == int(value) else str(value).strip()
