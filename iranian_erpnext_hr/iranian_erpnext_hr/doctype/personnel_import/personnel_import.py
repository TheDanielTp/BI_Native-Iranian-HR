import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html

from iranian_erpnext_hr.personnel import approval, terms, workbook
from iranian_erpnext_hr.personnel.importer import Importer
from iranian_erpnext_hr.problems import attempt

SHOWN = 200


class PersonnelImport(Document):
	"""Enter many people from one Excel workbook: all of it, or nothing."""

	def validate(self):
		if self.has_value_changed("file") or self.has_value_changed("company"):
			self.status, self.result = "New", None

	@frappe.whitelist()
	def start(self, save: bool = False) -> None:
		"""Check the file, and with ``save`` import it. Runs in the background, as the user who asked."""
		self.check_permission("write")
		if not self.file:
			frappe.throw(_("Attach the Excel file first."))
		if self.status in ("Running", "Imported"):
			frappe.throw(_("This import is {0}.").format(_(self.status)))
		self.db_set("status", "Running")
		frappe.enqueue_doc(
			self.doctype, self.name, "run", queue="long", timeout=3600, enqueue_after_commit=True, save=save
		)

	def run(self, save=False):
		self.check_permission("write")
		savepoint = "personnel_import"
		frappe.db.savepoint(savepoint)
		importer = None
		try:
			importer = Importer(self.company, workbook.read(self.content()))
			importer.run()
			if save and any(doctype == terms.ORDER for doctype, _name in importer.saved):
				_result, problem = attempt(lambda: approval.check_bulk(self))
				importer.problems += [problem] if problem else []
			status = "Has Errors" if importer.problems else "Imported" if save else "Checked"
			result = self.describe(importer, status)
		except Exception as error:
			frappe.log_error(title=f"Personnel import {self.name}")
			status, result = "Has Errors", escape_html(str(error))
		if status != "Imported":
			frappe.db.rollback(save_point=savepoint)
			for doctype, name in importer.saved if importer else ():
				frappe.clear_document_cache(doctype, name)
		self.db_set({"status": status, "result": result}, notify=True)

	def content(self):
		file = frappe.get_doc("File", {"file_url": self.file})
		file.check_permission("read")
		return file.get_content()

	def describe(self, importer, status):
		counts = "".join(
			f"<li>{escape_html(_(doctype))}: {number}</li>" for doctype, number in importer.counts().items()
		)
		if status != "Has Errors":
			title = _("Saved") if status == "Imported" else _("The file is correct. It would save")
			return f"<p>{title}:</p><ul>{counts}</ul>"
		rows = "".join(f"<li>{escape_html(problem)}</li>" for problem in importer.problems[:SHOWN])
		more = len(importer.problems) - SHOWN
		rest = f"<p>{_('And {0} more.').format(more)}</p>" if more > 0 else ""
		return f"<p>{_('Nothing was saved. Correct these rows')}:</p><ul>{rows}</ul>{rest}"


@frappe.whitelist()
def template() -> None:
	"""Download an empty workbook with the headings in the user's language."""
	frappe.has_permission("Personnel Import", "create", throw=True)
	frappe.response["filename"] = "personnel-import.xlsx"
	frappe.response["filecontent"] = workbook.template()
	frappe.response["type"] = "binary"
