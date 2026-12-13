"""The pay items offered to a company that writes its first policy. It can rename them, leave some out and add its own.

Each has a stable code, the abbreviation of its Salary Component. An empty insurance or tax treatment is an open legal
question: the company has to answer it.
"""

from dataclasses import dataclass, field

import frappe

from iranian_erpnext_hr.snapshot import choices


@dataclass(frozen=True)
class StandardItem:
	code: str
	name: str
	rule: str
	fixed: int = 0
	total: int = 0
	insurance: str = ""
	tax: str = ""
	row: dict = field(init=False, repr=False)

	def __post_init__(self):
		row = {
			"rule": self.rule,
			"in_fixed_wage": self.fixed,
			"in_total_wage": self.total,
			"insurance": self.insurance,
			"tax": self.tax,
			"part_month": "As in the Policy",
		}
		object.__setattr__(self, "row", row)


YES, NO, TAXABLE, EXEMPT, GIVEN = "Insurable", "Not Insurable", "Taxable", "Exempt", "Given Amount"

ITEMS = (
	StandardItem("BASE", "مزد مبنا", "Base Wage", 1, 1, YES, TAXABLE),
	StandardItem("SENIORITY", "پایه سنوات", "Seniority Base", 1, 1, YES, TAXABLE),
	StandardItem("JOB", "مزایای ثابت شغل", GIVEN, 1, 1, YES, TAXABLE),
	StandardItem("HOUSING", "حق مسکن", "Housing Allowance", 0, 1, YES),
	StandardItem("GOODS", "بن کالاهای اساسی", "Household Goods", 0, 1, YES),
	StandardItem("MARRIAGE", "حق تأهل", "Marriage Allowance", 0, 1, YES),
	StandardItem("CHILD", "حق اولاد", "Child Allowance", 0, 1, NO),
	StandardItem("OVERTIME", "اضافه‌کاری", "Overtime", insurance=YES, tax=TAXABLE),
	StandardItem("NIGHT", "شب‌کاری", "Night Work", insurance=YES, tax=TAXABLE),
	StandardItem("FRIDAY", "جمعه‌کاری", "Friday Work", insurance=YES, tax=TAXABLE),
	StandardItem("HOLIDAY", "تعطیل‌کاری", "Holiday Work", insurance=YES, tax=TAXABLE),
	StandardItem("SHIFT", "نوبت‌کاری", "Shift Allowance", insurance=YES, tax=TAXABLE),
	StandardItem("MISSION", "فوق‌العاده مأموریت", "Mission Allowance", insurance=NO),
	StandardItem("TRANSPORT", "ایاب و ذهاب", GIVEN, tax=TAXABLE),
	StandardItem("MEAL", "حق ناهار", GIVEN, tax=TAXABLE),
	StandardItem("PRODUCTIVITY", "کارانه", GIVEN, tax=TAXABLE),
	StandardItem("BONUS", "پاداش", GIVEN, tax=TAXABLE),
	StandardItem("INKIND", "مزایای غیرنقدی", GIVEN, tax="Non-Cash Limit"),
	StandardItem("EID", "عیدی", "Eid", insurance=NO, tax="Eid Limit"),
	StandardItem("SEVERANCE", "سنوات خدمت", "Severance", tax=EXEMPT),
	StandardItem("LEAVEPAY", "بازخرید مرخصی", "Unused Leave", insurance=NO, tax=EXEMPT),
	StandardItem("FEE", "حق‌المشاوره و حق حضور", GIVEN, tax=TAXABLE),
	StandardItem("RETRO", "مابه‌التفاوت ماه‌های پیش", "Difference of Earlier Months"),
	StandardItem("SSO_EE", "بیمه سهم کارمند", "Employee Insurance"),
	StandardItem("SSO_ER", "بیمه سهم کارفرما", "Employer Insurance"),
	StandardItem("SSO_UN", "بیمه بیکاری", "Unemployment Insurance"),
	StandardItem("TAX", "مالیات حقوق", "Salary Tax"),
	StandardItem("ROUND_IN", "گرد کردن ماه پیش", "Rounding Brought Forward"),
	StandardItem("ROUND_OUT", "انتقال گرد کردن به ماه بعد", "Rounding Carried Forward"),
)


def ensure_component(item):
	"""The Salary Component with the item's code and type, made if there is none."""
	component_type = choices.component_type(choices.RULES[item.rule])
	if name := frappe.db.get_value(
		"Salary Component", {"salary_component_abbr": item.code, "type": component_type}
	):
		return name
	if frappe.db.exists("Salary Component", item.name):
		return item.name
	component = frappe.get_doc(
		{
			"doctype": "Salary Component",
			"salary_component": item.name,
			"salary_component_abbr": item.code,
			"type": component_type,
			"depends_on_payment_days": 0,
		}
	)
	# HRMS warns that the component has no account. Iranian payroll takes the accounts from the site.
	muted, frappe.flags.mute_messages = frappe.flags.mute_messages, True
	try:
		component.insert()
	finally:
		frappe.flags.mute_messages = muted
	return component.name
