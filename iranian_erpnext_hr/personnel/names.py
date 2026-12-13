"""Records of a company are named like its cost centers: the title and the company's abbreviation."""

import frappe
from frappe import _


def company_name(doc):
	return f"{doc.title.strip()} - {frappe.get_cached_value('Company', doc.company, 'abbr')}"


def check_company(doc, *fields):
	"""The linked records belong to the company of the document."""
	for field in fields:
		if not doc.get(field):
			continue
		meta = doc.meta.get_field(field)
		company = frappe.db.get_value(meta.options, doc.get(field), "company")
		if company and company != doc.company:
			frappe.throw(
				_("{0} {1} does not belong to {2}.").format(_(meta.label), doc.get(field), doc.company)
			)
