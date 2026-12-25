"""The Iranian HR tile on the apps screen: HR staff land on their menu, employees on their own pay and leave.

The desk opens an app's route as it is when it is not a desk route, so one tile can lead two ways (design 15.8).
"""

import frappe
from frappe.utils import quote

from iranian_erpnext_hr.apps_screen import ROLES, SELF_SERVICE

no_cache = 1


def get_context(context):
	frappe.local.flags.redirect_location = landing()
	# temporary: a browser must not remember one user's landing for the next (Frappe's default is 301)
	raise frappe.Redirect(302)


def landing():
	if frappe.session.user == "Guest":
		return "/login?redirect-to=" + quote("/iranian-hr")
	roles = set(frappe.get_roles())
	if frappe.session.user == "Administrator" or roles & ROLES:
		return "/desk/iranian-hr"
	if roles & SELF_SERVICE:
		return "/desk/self-service"
	return "/desk"
