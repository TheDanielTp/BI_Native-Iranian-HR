"""The rows of a monthly input as an Excel sheet: download them, fill them in, and read them back into the draft."""

from dataclasses import dataclass
from io import BytesIO

import frappe
from frappe import _
from frappe.utils import cstr
from rahparvaz.localization.calendar import format_jalali

from iranian_erpnext_hr.inputs.times import clock, minutes
from iranian_erpnext_hr.personnel import workbook
from iranian_erpnext_hr.personnel.importer import Importer

PERSON = ("employee", "employee_name")


@dataclass(frozen=True)
class Table:
	"""The child table of a document. ``times`` are columns with hours and minutes."""

	doctype: str
	fields: tuple[str, ...]
	key: tuple[str, ...]  # what makes a row of a person the same row as before
	times: tuple[str, ...] = ()
	title: str = "Rows"

	def columns(self):
		meta = frappe.get_meta(self.doctype)
		return [(name, meta.get_label(name), meta.get_field(name)) for name in (*PERSON, *self.fields)]


def write(doc, table):
	from openpyxl import Workbook
	from openpyxl.styles import Font
	from openpyxl.utils import get_column_letter

	book = Workbook()
	page = book.active
	page.sheet_view.rightToLeft = frappe.local.lang in ("fa", "ar")
	page.freeze_panes = "C2"
	for index, (name, label, field) in enumerate(table.columns(), 1):
		page.cell(1, index, _(label)).font = Font(bold=True)
		page.column_dimensions[get_column_letter(index)].width = max(12, min(len(_(label)) + 3, 30))
		for line, row in enumerate(doc.rows, 2):
			cell = page.cell(line, index, shown(field, row.get(name)))
			if name in table.times:
				cell.number_format = "@"  # Excel would turn 30:15 into a date
	stream = BytesIO()
	book.save(stream)
	return stream.getvalue()


def shown(field, value):
	if value in (None, "", 0):
		return None
	if field.fieldtype == "Date":
		return format_jalali(value)
	if field.fieldtype == "Select":
		return _(value)
	return value


def read(doc, table, content):
	"""Put the rows of the file into the draft. Returns what changes, one sentence for each row; every mistake is listed first."""
	from openpyxl import load_workbook

	try:
		page = load_workbook(BytesIO(content), read_only=True, data_only=True).worksheets[0]
	except Exception:
		frappe.throw(_("The file is not an Excel workbook (.xlsx)."))
	fields = {name: field for name, _label, field in table.columns()}
	convert = Importer(doc.company, {})
	rows, wrong = [], []
	for line, cells in workbook.read_page(table, page):
		values = {}
		for name, cell in cells.items():
			if name == "employee_name":
				continue
			try:
				if name == "employee":
					values[name] = person_of(doc.company, workbook.as_text(cell))
				elif name in table.times:
					values[name] = clock(minutes(cell))
				else:
					values[name] = convert.value(fields[name], cell)
			except ValueError as error:
				wrong.append(_("Row {0}: {1}").format(line, f"{_(fields[name].label)}: {error}"))
		if "employee" not in cells:
			wrong.append(_("Row {0}: {1}").format(line, _("The employee is missing.")))
		rows.append(values)
	if wrong:
		frappe.throw("<br>".join(map(frappe.utils.escape_html, wrong)), title=_("Nothing Was Read"))
	if not rows:
		frappe.throw(_("The file has no rows."))
	before = {key_of(row, table): row for row in doc.rows}
	doc.set("rows", rows)
	return changes(before, {key_of(row, table): row for row in doc.rows}, table, fields)


def person_of(company, text):
	"""By the ID of the employee, or by the employee number."""
	name = frappe.db.get_value("Employee", {"name": text, "company": company}) or frappe.db.get_value(
		"Employee", {"employee_number": text, "company": company}
	)
	if not name:
		raise ValueError(_("{0} has no employee with the number {1}.").format(company, text))
	return name


def key_of(row, table):
	return (row.employee, *(cstr(row.get(field) or "") for field in table.key))


def changes(before, after, table, fields):
	result = []
	names = {}

	def name_of(row):
		if row.employee not in names:
			names[row.employee] = frappe.db.get_value("Employee", row.employee, "employee_name")
		return names[row.employee]

	for key, row in after.items():
		if key not in before:
			result.append(_("New: {0}").format(name_of(row)))
			continue
		old = before[key]
		different = [
			f"{_(fields[name].label)}: {shown(fields[name], old.get(name)) or '-'} → {shown(fields[name], row.get(name)) or '-'}"
			for name in table.fields
			if cstr(old.get(name) or "") != cstr(row.get(name) or "")
		]
		if different:
			result.append(f"{name_of(row)}: {', '.join(different)}")
	result += [_("Removed: {0}").format(name_of(row)) for key, row in before.items() if key not in after]
	return result


class SheetInput:
	"""For documents whose rows can be filled in with Excel. They name their ``TABLE``."""

	@frappe.whitelist()
	def download_rows(self) -> None:
		self.check_permission("read")
		frappe.response["filename"] = f"{self.name}.xlsx"
		frappe.response["filecontent"] = write(self, self.TABLE)
		frappe.response["type"] = "binary"

	@frappe.whitelist(methods=["POST"])
	def read_rows(self, file_url: str, save: bool = False) -> list[str]:
		"""What the file would change, and with ``save`` change it."""
		doc = frappe.get_doc(self.doctype, self.name)
		doc.check_permission("write")
		if doc.docstatus:
			frappe.throw(_("{0} is submitted already.").format(self.name))
		file = frappe.get_doc("File", {"file_url": file_url, "attached_to_name": self.name})
		file.check_permission("read")
		found = read(doc, self.TABLE, file.get_content())
		if save:
			if doc.meta.has_field("source"):
				doc.source = "Excel"
			doc.save()
		else:
			doc.run_method("validate")  # the same refusals as when it is saved
		return found
