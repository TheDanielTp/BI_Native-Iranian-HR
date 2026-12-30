app_name = "iranian_erpnext_hr"
app_title = "Iranian ERPNext HR"
app_publisher = "Veresk"
app_description = "Iranian HR and payroll for ERPNext and Frappe HR"
app_email = "info@veresk.org"
app_license = "mit"

# Apps
# ------------------

# Installed before this app. `rahparvaz` is in a private repository under another name, so bench cannot
# fetch it: get it first. It supplies the Jalali calendar, Tafsili, voucher register and cheques.
required_apps = ["frappe/erpnext", "frappe/hrms", "rahparvaz"]

# The app's icon on the desk's apps screen, after ERPNext (1), Frappe HR (2) and Iranian Accounting (3).
# It opens the app's own home. The dock below is the app's own and does not mount on Frappe HR's, since
# mounting would take the icon off the apps screen.
app_home = "/desk/iranian-hr"
add_to_apps_screen = [
	{
		"name": "iranian_erpnext_hr",
		"logo": "/assets/iranian_erpnext_hr/images/iranian-hr-logo.svg",
		"title": "Iranian HR",
		# not a desk route, so the desk opens it as it is and it sends each user to their own landing
		"route": "/iranian-hr",
		"has_permission": "iranian_erpnext_hr.apps_screen.has_app_permission",
		"sequence_id": 4,
	}
]

# The dock, the rail down the left of the desk, is a document rather than a hook. Author it in
# Manage Dock on a developer-mode site and press Export to App, and it is written to
# `iranian_erpnext_hr/dock/iranian_erpnext_hr/iranian_erpnext_hr.json` for git to carry. An app that ships none has no
# rail: its sidebar gets a switcher in the header instead.
#
# A companion app, one that extends a host app rather than standing on its own, says so with
# `mount_on` on that same record, and its entries are appended to the host's rail. Mounting keeps
# the companion off the apps screen, so it takes precedence over any add_to_apps_screen above.

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/iranian_erpnext_hr/css/iranian_erpnext_hr.css"
# app_include_js = "/assets/iranian_erpnext_hr/js/iranian_erpnext_hr.js"

# include js, css files in header of web template
# web_include_css = "/assets/iranian_erpnext_hr/css/iranian_erpnext_hr.css"
# web_include_js = "/assets/iranian_erpnext_hr/js/iranian_erpnext_hr.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "iranian_erpnext_hr/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_kanban_js = {"doctype" : "public/js/doctype_kanban.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "iranian_erpnext_hr/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "iranian_erpnext_hr.utils.jinja_methods",
# 	"filters": "iranian_erpnext_hr.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "iranian_erpnext_hr.install.before_install"
# after_install = "iranian_erpnext_hr.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "iranian_erpnext_hr.uninstall.before_uninstall"
# after_uninstall = "iranian_erpnext_hr.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "iranian_erpnext_hr.utils.before_app_install"
# after_app_install = "iranian_erpnext_hr.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "iranian_erpnext_hr.utils.before_app_uninstall"
# after_app_uninstall = "iranian_erpnext_hr.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "iranian_erpnext_hr.build.after_build"

# To hook into the build process of other apps
# The list of apps being built is passed as an argument

# after_app_build = "iranian_erpnext_hr.build.after_app_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "iranian_erpnext_hr.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["iranian_erpnext_hr.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"iranian_erpnext_hr.tasks.all"
# 	],
# 	"daily": [
# 		"iranian_erpnext_hr.tasks.daily"
# 	],
# 	"hourly": [
# 		"iranian_erpnext_hr.tasks.hourly"
# 	],
# 	"weekly": [
# 		"iranian_erpnext_hr.tasks.weekly"
# 	],
# 	"monthly": [
# 		"iranian_erpnext_hr.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "iranian_erpnext_hr.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "iranian_erpnext_hr.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "iranian_erpnext_hr.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "iranian_erpnext_hr.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["iranian_erpnext_hr.utils.before_request"]
# after_request = ["iranian_erpnext_hr.utils.after_request"]

# Job Events
# ----------
# before_job = ["iranian_erpnext_hr.utils.before_job"]
# after_job = ["iranian_erpnext_hr.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"iranian_erpnext_hr.auth.validate"
# ]

# on_social_login = "iranian_erpnext_hr.auth.on_social_login"

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []


# What this app uses
# ------------------

after_install = "iranian_erpnext_hr.setup.install.after_install"
after_migrate = ["iranian_erpnext_hr.setup.install.after_migrate"]

# what payroll still owes the books before rahparvaz closes a fiscal year (design 15.4, I2)
rahparvaz_year_end_checks = ["iranian_erpnext_hr.payroll.year_end.year_end_problems"]
# our vouchers come from payroll, for an account that takes postings only from chosen sources
rahparvaz_posting_journal_links = {"ir_payroll_document": "payroll"}

extend_doctype_class = {
	"Salary Slip": ["iranian_erpnext_hr.hrms_adapter.salary_slip.SalarySlipExtension"],
	"Payroll Entry": ["iranian_erpnext_hr.hrms_adapter.payroll_entry.PayrollEntryExtension"],
}

_only_by_month = "iranian_erpnext_hr.payroll.locks.only_by_month"
_refuse_replaced = {"before_insert": "iranian_erpnext_hr.hrms_adapter.guards.refuse_replaced"}

doc_events = {
	"Employee": {
		"validate": "iranian_erpnext_hr.personnel.employee.validate",
		"on_update": "iranian_erpnext_hr.payroll.locks.employee_changed",
	},
	"Salary Slip": {
		"onload": "iranian_erpnext_hr.hrms_adapter.salary_slip.tell_form",
		"before_validate": _only_by_month,
		"before_cancel": _only_by_month,
		"on_update": "iranian_erpnext_hr.hrms_adapter.salary_slip.keep_record",
		"on_submit": "iranian_erpnext_hr.hrms_adapter.salary_slip.activate_record",
		"on_cancel": "iranian_erpnext_hr.hrms_adapter.salary_slip.supersede_record",
		"on_trash": [_only_by_month, "iranian_erpnext_hr.hrms_adapter.salary_slip.supersede_record"],
	},
	"Payroll Entry": {
		"onload": "iranian_erpnext_hr.hrms_adapter.salary_slip.tell_form",
		"before_validate": _only_by_month,
		"before_cancel": [
			_only_by_month,
			"iranian_erpnext_hr.hrms_adapter.payroll_entry.refuse_cancel_when_posted",
		],
		"on_trash": _only_by_month,
	},
	"Additional Salary": {
		"before_submit": "iranian_erpnext_hr.payroll.locks.check_additional_salary",
		"before_update_after_submit": "iranian_erpnext_hr.payroll.locks.check_additional_salary",
		"before_cancel": "iranian_erpnext_hr.payroll.locks.check_additional_salary",
	},
	"Salary Structure Assignment": {
		"validate": "iranian_erpnext_hr.hrms_adapter.guards.only_own_structure",
	},
	"Journal Entry": {
		"before_cancel": "iranian_erpnext_hr.posting.vouchers.refuse_own_cancel",
	},
	"Leave Application": {
		"validate": "iranian_erpnext_hr.attendance.hooks.check_earned",
		"before_submit": "iranian_erpnext_hr.attendance.hooks.leave_changed",
		"before_cancel": "iranian_erpnext_hr.attendance.hooks.leave_changed",
	},
	"Attendance": {
		"before_submit": "iranian_erpnext_hr.attendance.hooks.attendance_changed",
		"before_cancel": "iranian_erpnext_hr.attendance.hooks.attendance_changed",
	},
	"Job Requisition": {
		"validate": "iranian_erpnext_hr.personnel.hiring.validate",
	},
	"Leave Type": {
		"validate": "iranian_erpnext_hr.attendance.hooks.check_leave_type",
	},
	# the keys of hrms_adapter.guards.REPLACED
	"Arrear": _refuse_replaced,
	"Payroll Correction": _refuse_replaced,
	"Gratuity": _refuse_replaced,
	"Overtime Slip": _refuse_replaced,
	"Salary Withholding": _refuse_replaced,
	"Employee Benefit Application": _refuse_replaced,
	"Employee Benefit Claim": _refuse_replaced,
	"Employee Promotion": _refuse_replaced,
	"Employee Transfer": _refuse_replaced,
}

jinja = {
	"methods": [
		"iranian_erpnext_hr.personnel.prints.first_order",
		"iranian_erpnext_hr.personnel.prints.site_title",
		"iranian_erpnext_hr.personnel.prints.department_title",
		"iranian_erpnext_hr.records.payslip.payslip",
	],
}

# a deleted slip leaves its approved calculation behind
ignore_links_on_delete = ["Payroll Calculation Record"]

scheduler_events = {
	"daily": [
		"iranian_erpnext_hr.personnel.terms.sync_all",
		"iranian_erpnext_hr.personnel.reminders.send",
		"iranian_erpnext_hr.inputs.plans.refresh_ended",
	],
}

permission_query_conditions = {
	"Employee": "iranian_erpnext_hr.access.employee_query",
	"Salary Slip": "iranian_erpnext_hr.access.own_query",
	"Payroll Entry": "iranian_erpnext_hr.access.payroll_query",
	"Salary Structure Assignment": "iranian_erpnext_hr.access.payroll_query",
	"Additional Salary": "iranian_erpnext_hr.access.payroll_query",
	"Payroll Policy": "iranian_erpnext_hr.access.payroll_query",
	"Payroll Month": "iranian_erpnext_hr.access.month_query",
	"Payroll Item Batch": "iranian_erpnext_hr.access.payroll_query",
	"Payroll Deduction Type": "iranian_erpnext_hr.access.payroll_query",
	"Payroll Deduction Plan": "iranian_erpnext_hr.access.own_query",
	"Payroll Calculation Record": "iranian_erpnext_hr.access.payroll_query",
	"Payroll Opening Balance": "iranian_erpnext_hr.access.payroll_query",
	"Payroll Recalculation": "iranian_erpnext_hr.access.payroll_query",
	"Employment Contract": "iranian_erpnext_hr.access.own_query",
	"Personnel Order": "iranian_erpnext_hr.access.own_query",
	"Personnel Order Run": "iranian_erpnext_hr.access.payroll_query",
	"Job Group Wage": "iranian_erpnext_hr.access.payroll_query",
	"Personnel Import": "iranian_erpnext_hr.access.payroll_query",
	"Headcount Approval": "iranian_erpnext_hr.access.headcount_query",
	"Disciplinary Record": "iranian_erpnext_hr.access.own_query",
	"Employment Guarantee": "iranian_erpnext_hr.access.own_query",
	"Employee Change Request": "iranian_erpnext_hr.access.own_draft_query",
	"Hourly Leave": "iranian_erpnext_hr.access.own_draft_query",
	"Mission Order": "iranian_erpnext_hr.access.own_draft_query",
}

has_permission = {
	"Employee": "iranian_erpnext_hr.access.employee_permission",
	"Salary Slip": "iranian_erpnext_hr.access.own_permission",
	"Payroll Entry": "iranian_erpnext_hr.access.payroll_permission",
	"Salary Structure Assignment": "iranian_erpnext_hr.access.payroll_permission",
	"Additional Salary": "iranian_erpnext_hr.access.payroll_permission",
	"Payroll Policy": "iranian_erpnext_hr.access.payroll_permission",
	"Payroll Month": "iranian_erpnext_hr.access.month_permission",
	"Payroll Item Batch": "iranian_erpnext_hr.access.payroll_permission",
	"Payroll Deduction Type": "iranian_erpnext_hr.access.payroll_permission",
	"Payroll Deduction Plan": "iranian_erpnext_hr.access.own_permission",
	"Payroll Calculation Record": "iranian_erpnext_hr.access.payroll_permission",
	"Payroll Opening Balance": "iranian_erpnext_hr.access.payroll_permission",
	"Payroll Recalculation": "iranian_erpnext_hr.access.payroll_permission",
	"Employment Contract": "iranian_erpnext_hr.access.own_permission",
	"Personnel Order": "iranian_erpnext_hr.access.own_permission",
	"Personnel Order Run": "iranian_erpnext_hr.access.payroll_permission",
	"Job Group Wage": "iranian_erpnext_hr.access.payroll_permission",
	"Personnel Import": "iranian_erpnext_hr.access.payroll_permission",
	"Headcount Approval": "iranian_erpnext_hr.access.headcount_permission",
	"Disciplinary Record": "iranian_erpnext_hr.access.own_permission",
	"Employment Guarantee": "iranian_erpnext_hr.access.own_permission",
	"Employee Change Request": "iranian_erpnext_hr.access.own_draft_permission",
	"Hourly Leave": "iranian_erpnext_hr.access.own_draft_permission",
	"Mission Order": "iranian_erpnext_hr.access.own_draft_permission",
}

doctype_js = {
	"Payroll Entry": "public/js/payroll_entry.js",
	"Salary Slip": "public/js/salary_slip.js",
	"Monthly Work Summary": "public/js/sheet_input.js",
	"Payroll Item Batch": "public/js/sheet_input.js",
	"Employee Onboarding": "public/js/employee_onboarding.js",
	"Employee Onboarding Template": "public/js/boarding_template.js",
	"Employee Separation Template": "public/js/boarding_template.js",
}
