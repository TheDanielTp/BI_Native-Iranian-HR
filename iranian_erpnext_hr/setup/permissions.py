"""Roles and the permissions of HRMS documents that show pay.

Run once, at installation, so that later changes by the administrator stay. Roles are the same for every company of the
site: the people who run payroll need a payroll role, also in a company that keeps the HRMS calculation.
"""

import frappe
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.permissions import setup_custom_perms

from iranian_erpnext_hr.setup import MODULE

SELF_SERVICE = "Employee Self Service"
ROLES = ("Payroll User", "Payroll Manager", "Group HR Viewer")

# fields of Employee that only payroll changes
PAY_FIELDS = ("ctc", "salary_currency", "salary_mode", "bank_name", "bank_ac_no", "iban")

RIGHTS = (
	"select read write create delete submit cancel amend report export import share print email mask"
).split()
VIEW = "read report print"
EDIT = "read write create report print"
ALL = "read write create delete submit cancel amend report export print email"

# doctype -> {(role, level): rights}; "" removes the role
PAY_DOCUMENTS = {
	"Salary Slip": {
		("HR User", 0): "",
		("HR Manager", 0): "",
		("Payroll User", 0): EDIT,
		("Payroll Manager", 0): ALL,
		("Auditor", 0): VIEW,
	},
	# submitting a Payroll Entry only makes draft slips
	"Payroll Entry": {
		("HR Manager", 0): "",
		("Payroll User", 0): EDIT + " submit",
		("Payroll Manager", 0): ALL,
		("Auditor", 0): VIEW,
	},
	"Salary Structure": {
		("HR User", 0): "",
		("HR Manager", 0): "",
		("Payroll User", 0): "read",
		("Payroll Manager", 0): ALL,
		("Auditor", 0): VIEW,
	},
	"Salary Structure Assignment": {
		("System Manager", 0): "",
		("HR User", 0): "",
		("HR Manager", 0): "",
		("Payroll User", 0): "read report",
		("Payroll Manager", 0): ALL,
		("Auditor", 0): VIEW,
	},
	"Additional Salary": {
		("HR User", 0): "",
		("HR Manager", 0): "",
		("Payroll User", 0): EDIT,
		("Payroll Manager", 0): ALL,
		("Auditor", 0): VIEW,
	},
	"Salary Component": {
		("Payroll User", 0): "read",
		("Payroll Manager", 0): "read write create report",
		("Auditor", 0): "read",
	},
	"Employee": {
		("Payroll User", 0): VIEW,
		# Frappe lets a role write a protected field only if it may also write the document
		("Payroll Manager", 0): "read write report print",
		("Auditor", 0): VIEW,
		("Employee", 1): "read",
		(SELF_SERVICE, 1): "read",
		("HR Manager", 1): "read",
		("Payroll User", 1): "read",
		("Payroll Manager", 1): "read write",
		("Auditor", 1): "read",
	},
}

# records the payroll forms refer to. The payroll roles pick from them; the forms also read the defaults of the company.
LINKED_RECORDS = {
	"Company": "read select",
	"Account": "select",
	"Cost Center": "select",
	"Project": "select",
	"Branch": "select",
	"Department": "select",
	"Designation": "select",
	"Employee Grade": "select",
	"Customer": "select",
	"Supplier": "select",
}


# HR runs the exit tasks; HRMS lets only a system manager submit them. Payroll names a cycle when it lists people from an
# appraisal, without seeing the appraisals.
HR_DOCUMENTS = {
	"Employee Separation": {
		("HR Manager", 0): "read write create submit cancel amend report export print email share"
	},
	"Appraisal Cycle": {("Payroll User", 0): "select", ("Payroll Manager", 0): "select"},
}


def open_hr_documents():
	"""Also run by a patch on older sites. What an administrator already set for a document stays."""
	for doctype, permissions in HR_DOCUMENTS.items():
		if frappe.db.exists("Custom DocPerm", {"parent": doctype}):
			continue
		for (role, level), rights in permissions.items():
			set_rights(doctype, role, level, rights)
		frappe.clear_cache(doctype=doctype)


def setup():
	create_roles()
	protect_pay_fields()
	for doctype, permissions in PAY_DOCUMENTS.items():
		for (role, level), rights in permissions.items():
			set_rights(doctype, role, level, rights)
		frappe.clear_cache(doctype=doctype)
	for doctype, rights in LINKED_RECORDS.items():
		for role in ("Payroll User", "Payroll Manager"):
			set_rights(doctype, role, 0, rights)
		frappe.clear_cache(doctype=doctype)
	open_hr_documents()
	close_hrms_pay_reports()
	protect_self_service()


def create_roles():
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
				ignore_permissions=True
			)


def protect_pay_fields():
	for fieldname in PAY_FIELDS:
		setter = make_property_setter(
			"Employee", fieldname, "permlevel", 1, "Int", validate_fields_for_doctype=False
		)
		setter.db_set("module", MODULE)


def close_hrms_pay_reports():
	"""The pay reports of HRMS read salary slips without any permission check, so whoever may open one sees every company. They
	are left to the Administrator; an administrator can give a role back with Role Permission for Page and Report."""
	for report in frappe.get_all("Report", {"module": "Payroll", "is_standard": "Yes"}, pluck="name"):
		name = frappe.db.get_value("Custom Role", {"report": report})
		custom = frappe.get_doc("Custom Role", name) if name else frappe.new_doc("Custom Role")
		custom.update({"report": report, "roles": [{"role": "Administrator"}]})
		custom.save(ignore_permissions=True)


def set_rights(doctype, role, level, rights):
	"""Give a role exactly these rights on a doctype, at one permission level."""
	rights = rights.split()
	setup_custom_perms(doctype)
	filters = {"parent": doctype, "role": role, "permlevel": level, "if_owner": 0}
	name = frappe.db.get_value("Custom DocPerm", filters)
	if not rights:
		if name:
			frappe.delete_doc("Custom DocPerm", name, ignore_permissions=True, force=True)
		return
	permission = frappe.get_doc("Custom DocPerm", name) if name else frappe.new_doc("Custom DocPerm")
	permission.update({**filters, "parenttype": "DocType", "parentfield": "permissions"})
	permission.update({right: int(right in rights) for right in RIGHTS if permission.meta.has_field(right)})
	permission.save(ignore_permissions=True)


def protect_self_service():
	"""HRMS lets a self-service user write their own Employee record, bank account included. It repeats that whenever it sets
	the user type up again, so this also runs after every migration. A site may allow it in Iranian HR Settings (design
	15.9, R12); then this gives the write back and a migration keeps it."""
	if not frappe.db.exists("User Type", SELF_SERVICE):
		return
	allowed = 1 if frappe.db.get_single_value("Iranian HR Settings", "self_service_edits_employee") else 0
	user_type = frappe.get_doc("User Type", SELF_SERVICE)
	rows = [
		row for row in user_type.user_doctypes if row.document_type == "Employee" and row.write != allowed
	]
	if rows:
		for row in rows:
			row.write = allowed
		user_type.flags.ignore_links = True
		user_type.save(ignore_permissions=True)
	# saving the user type brings the permission of its role up to date, but only while users have that type
	for name in frappe.get_all(
		"Custom DocPerm", {"parent": "Employee", "role": SELF_SERVICE, "write": 1 - allowed}, pluck="name"
	):
		frappe.db.set_value("Custom DocPerm", name, "write", allowed)
	frappe.clear_cache(doctype="Employee")
