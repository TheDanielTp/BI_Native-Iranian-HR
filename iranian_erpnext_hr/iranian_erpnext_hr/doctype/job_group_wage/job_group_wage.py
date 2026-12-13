import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime


class JobGroupWage(Document):
	"""The daily wage of each job group, for a company with a job-classification plan (طرح طبقه‌بندی مشاغل)."""

	def validate(self):
		groups = [row.job_group for row in self.rows]
		if len(set(groups)) != len(groups):
			frappe.throw(_("A job group is listed twice."))
		for row in self.rows:
			if row.job_group < 1 or row.wage <= 0 or row.wage != int(row.wage):
				frappe.throw(_("Row {0}: the job group or the wage is not possible.").format(row.idx))

	def before_submit(self):
		self.submitted_on = now_datetime()


def wage_of(company, job_group, day):
	"""The wage of a job group on a day, or ``None`` if the company has no table or the person has no group."""
	if not job_group:
		return None
	table = frappe.get_all(
		"Job Group Wage",
		{"company": company, "docstatus": 1, "effective_from": ("<=", day)},
		order_by="effective_from desc, submitted_on desc",
		limit=1,
		pluck="name",
	)
	if not table:
		return None
	wage = frappe.db.get_value("Job Group Wage Row", {"parent": table[0], "job_group": job_group}, "wage")
	if not wage:
		frappe.throw(_("{0} has no wage for the job group {1}.").format(table[0], job_group))
	return int(wage)
