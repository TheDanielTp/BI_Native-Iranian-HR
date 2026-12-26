"""The fields this app adds to Employee and Salary Slip. The national and postal code are from ``rahparvaz``."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from iranian_erpnext_hr.setup import MODULE

EDUCATION = ("Below Diploma", "Diploma", "Associate Degree", "Bachelor", "Master", "Doctorate")
MILITARY = ("Completed", "Exempt", "In Service", "Not Completed", "Not Applicable")


def field(fieldname, fieldtype, label=None, **values):
	return {"fieldname": fieldname, "fieldtype": fieldtype, "label": label, **values}


def select(fieldname, label, options, **values):
	return field(fieldname, "Select", label, options="\n".join(("", *options)), **values)


EMPLOYEE = (
	field("ir_personnel_tab", "Tab Break", "Iranian Personnel File"),
	field("ir_identity_section", "Section Break", "Identity Certificate"),
	field("ir_father_name", "Data", "Father's Name"),
	field("ir_certificate_number", "Data", "Identity Certificate Number"),
	field("ir_identity_column", "Column Break"),
	field("ir_certificate_place", "Data", "Place of Issue of the Certificate"),
	field("ir_nationality", "Link", "Nationality", options="Country"),
	field("ir_staff_section", "Section Break", "Education and Post"),
	select("ir_education", "Highest Education", EDUCATION),
	select("ir_military_status", "Military Service", MILITARY),
	field("ir_veteran_status", "Data", "Veteran Status", description="With the number of the document."),
	field("ir_staff_column", "Column Break"),
	field(
		"ir_site",
		"Link",
		"Work Site",
		options="Payroll Site",
		read_only=1,
		no_copy=1,
		in_standard_filter=1,
		description="From the personnel order in force, like department, designation and grade.",
	),
	select("ir_staff_category", "Staff Category", ("Head Office", "Line Staff"), read_only=1, no_copy=1),
	field("ir_insurance_section", "Section Break", "Social Security"),
	field("ir_insurance_number", "Data", "Insurance Number", no_copy=1),
	field("ir_insurance_column", "Column Break"),
	field("ir_sso_job_title", "Data", "Job Title in the Insurance List"),
	field("ir_sso_job_code", "Data", "Job Code in the Insurance List"),
	field("ir_insurance_table_section", "Section Break", hide_border=1),
	field(
		"ir_insurance_periods", "Table", "Insurance Status", options="Employee Insurance Period", no_copy=1
	),
	field("ir_tax_section", "Section Break", "Salary Tax"),
	field(
		"ir_tax_periods",
		"Table",
		"Tax Status",
		options="Employee Tax Period",
		no_copy=1,
		description="A tax status begins and ends with a Jalali month.",
	),
	field(
		"ir_tax_reliefs",
		"Table",
		"Tax Reliefs",
		options="Employee Tax Relief",
		no_copy=1,
		description="A tax group or exemption the person has, from and to a Jalali month. What it does is in the salary "
		"tax parameters of the year.",
	),
	field("ir_dependants_section", "Section Break", "Family"),
	field("ir_dependants", "Table", "Family Members", options="Employee Dependant", no_copy=1),
	field("ir_group_service_section", "Section Break", "Service in the Group", collapsible=1),
	field(
		"ir_group_service",
		"Table",
		"Service in the Group",
		options="Employee Group Service",
		no_copy=1,
		description="Work for other companies of the group before this one. The payroll policy says whether the severance of a "
		"termination counts it. Earlier employers outside the group are not entered here.",
	),
	field("ir_hard_job_section", "Section Break", "Hard and Harmful Job", collapsible=1),
	field(
		"ir_hard_job_periods",
		"Table",
		"Hard and Harmful Job",
		options="Employee Hard Job Period",
		no_copy=1,
		description="A full week has 36 hours, and overtime is not allowed.",
	),
	field("ir_cost_section", "Section Break", "Cost Split", collapsible=1),
	field(
		"ir_cost_splits",
		"Table",
		"Cost Split",
		options="Employee Cost Split",
		no_copy=1,
		description="Only for somebody whose cost is shared between cost centers, from and to a Jalali month; the shares "
		"of a month add up to 100. Without it the cost goes to the work site's cost center.",
	),
)
# the tab follows the last field of the Profile tab, which is before Exit
AFTER = "internal_work_history"


SALARY_SLIP = (
	field(
		"ir_outdated",
		"Check",
		"Outdated",
		read_only=1,
		no_copy=1,
		print_hide=1,
		in_standard_filter=1,
		insert_after="status",
		depends_on="ir_outdated",
		description="Something changed after the calculation. Calculate the Payroll Month again.",
	),
)


JOURNAL_ENTRY = (
	field(
		"ir_payroll_doctype",
		"Link",
		"Made by",
		options="DocType",
		read_only=1,
		no_copy=1,
		print_hide=1,
		insert_after="user_remark",
	),
	field(
		"ir_payroll_document",
		"Dynamic Link",
		"Payroll Document",
		options="ir_payroll_doctype",
		read_only=1,
		no_copy=1,
		print_hide=1,
		search_index=1,
		insert_after="ir_payroll_doctype",
		description="A payroll voucher is cancelled through this document.",
	),
)


# leave, attendance and shifts (design 12); the job code of a designation (15.4, P3)
OTHERS = {
	"Designation": (
		field(
			"ir_sso_job_code",
			"Data",
			"Job Code in the Insurance List",
			insert_after="designation_name",
			description="From the Social Security Organization's list of jobs. People of this designation without a code of "
			"their own are listed with it.",
		),
	),
	"Leave Type": (
		field(
			"ir_paid_by_sso",
			"Check",
			"Paid by the Social Security Organization",
			insert_after="is_lwp",
			description="Sick and maternity leave: the employer pays nothing for these days.",
		),
	),
	# hiring and training (design 15.11)
	"Job Requisition": (
		field(
			"ir_site",
			"Link",
			"Work Site",
			options="Payroll Site",
			insert_after="department",
			description="With the kind of contract and the staff category, it is compared with the approved headcount.",
		),
		select(
			"ir_contract_kind",
			"Kind of Contract",
			("Full Time", "Part Time", "Hourly", "Consultant", "Labour Supply", "Apprentice"),
			insert_after="ir_site",
		),
		select(
			"ir_staff_category",
			"Staff Category",
			("Head Office", "Line Staff"),
			insert_after="ir_contract_kind",
		),
	),
	"Training Event": (
		field(
			"ir_hours",
			"Float",
			"Hours of Training",
			insert_after="end_time",
			allow_on_submit=1,
			non_negative=1,
			description="Of one person, without breaks and nights. A Training Result can give a person other hours.",
		),
	),
	"Shift Type": (
		select(
			"ir_period",
			"Part of the Day",
			("Morning", "Evening", "Night"),
			insert_after="end_time",
			description="For the premium of people who rotate between parts of the day (Labour Code Art. 56).",
		),
	),
	"Leave Adjustment": (
		field(
			"ir_hourly_leave",
			"Check",
			"Hourly Leave",
			read_only=1,
			no_copy=1,
			insert_after="reason_for_adjustment",
			description="Made by the Payroll Month: the hourly leave of the approved months of the year.",
		),
	),
	"Employee Checkin": (
		field(
			"ir_import",
			"Link",
			"Imported by",
			options="Attendance Device Import",
			read_only=1,
			no_copy=1,
			search_index=1,
			insert_after="device_id",
		),
	),
}


def ensure():
	fields, previous = [], AFTER
	for entry in EMPLOYEE:
		fields.append({**entry, "insert_after": previous, "module": MODULE})
		previous = entry["fieldname"]
	slip = [{**entry, "module": MODULE} for entry in SALARY_SLIP]
	journal = [{**entry, "module": MODULE} for entry in JOURNAL_ENTRY]
	others = {
		doctype: [{**entry, "module": MODULE} for entry in entries] for doctype, entries in OTHERS.items()
	}
	create_custom_fields(
		{"Employee": fields, "Salary Slip": slip, "Journal Entry": journal, **others}, update=True
	)
	for doctype in ("Employee", "Salary Slip", "Journal Entry", *OTHERS):
		frappe.clear_cache(doctype=doctype)
