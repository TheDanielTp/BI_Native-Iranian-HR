"""What the words on the forms mean to the engine. A form shows the label on the left; the engine gets the value on the right."""

from fractions import Fraction

from iranian_erpnext_hr.engine import law, rounding
from iranian_erpnext_hr.engine import model as m
from iranian_erpnext_hr.engine import settlement as s

NOT_USED = "Not Used"
WITH_PREMIUM = "With the Premium Below"
BASES = {"Fixed Wage": m.FIXED_WAGE, "Total Wage": m.TOTAL_WAGE, NOT_USED: None}
DIFFERENCES = {
	"The Month They Belong To": m.MONTH_IT_BELONGS_TO,
	"The Month Paid": m.MONTH_PAID,
	NOT_USED: None,
}
PART_TIME = {"By Contracted Share": m.BY_SHARE, "In Full": m.IN_FULL, NOT_USED: None}

OVERPAID_BY_HAND = "Refused, Settled by Hand"
# fields of Payroll Policy that have the same name in the engine's Policy
SWITCHES = {
	"esfand_days": {"29 Days": 29, "30 Days": 30},
	"part_month": {
		"By Days of the Month": m.BY_MONTH_DAYS,
		"By 30 Days": m.BY_THIRTY,
		"Not Reduced": m.NOT_REDUCED,
	},
	"premium_base": BASES,
	"shift_base": BASES,
	"hours_in_day": {"7.33": Fraction("7.33"), "44/6": Fraction(44, 6), NOT_USED: None},
	"insurance_rounding": {"Nearest": rounding.NEAREST, "Up": rounding.UP, "Down": rounding.DOWN},
	"ceiling_shared_by": {"Shared by Days": m.BY_DAYS, "Shared by Pay": m.BY_PAY, NOT_USED: None},
	"difference_insured_in": DIFFERENCES,
	"allowances_in_tax": {
		"Taxed": m.ALLOWANCES_TAXED,
		"Exempt up to the Approved Amount": m.ALLOWANCES_EXEMPT,
	},
	"insurance_in_tax": {
		"Deduct All": m.DEDUCT_ALL,
		"Deduct 2/7": m.DEDUCT_TWO_SEVENTHS,
		"Deduct Nothing": m.DEDUCT_NOTHING,
	},
	"tax_method": {"Each Month Alone": m.MONTH_ALONE, "Year to Date": m.YEAR_TO_DATE},
	"part_month_exemption": {"Full Month": m.FULL_MONTH, "By Days": m.BY_DAYS},
	"difference_taxed_in": DIFFERENCES,
	"part_time_insurance_floor": PART_TIME,
	# design 15.9: what the engine did with one reading before
	"esfand_part": {
		"Each Paid Day Counts 30/29": m.EACH_DAY,
		"Only a Whole Month Is Paid as 30": m.FULL_MONTH_ONLY,
		NOT_USED: None,
	},
	"daily_divisor": {
		"As Monthly Allowances in a Part Month": m.AS_PART_MONTH,
		"30": m.BY_THIRTY,
		"The Days of the Month": m.BY_MONTH_DAYS,
	},
	"shortfall_reduces": {
		"The Wage Only": m.WAGE_ONLY,
		"The Wage and Monthly Items": m.WITH_MONTHLY,
		NOT_USED: None,
	},
	"given_status": {"Follows the Status on the Last Day": m.LAST_DAY, "Is Refused": m.REFUSE},
	"no_insured_days": {"Not Insured, with a Note": m.NOT_INSURED, "Refused": m.REFUSE},
	"part_month_brackets": {
		"All Brackets": m.ALL_BRACKETS,
		"Only the Exemption": m.EXEMPTION_ONLY,
		NOT_USED: None,
	},
	"part_month_days": {"Employed Days": m.EMPLOYED_DAYS, "Paid Days": m.PAID_DAYS, NOT_USED: None},
	"overpayment": {
		"Net Pay Recovered by a Deduction Plan": m.NET_PLAN,
		OVERPAID_BY_HAND: m.REFUSE,
	},
	"reduction_other_employer": {
		"Applies to It Too": True,
		"Main-Employer Brackets Only": False,
		NOT_USED: None,
	},
}
# the other questions of the form
PART_TIME_ALLOWANCES = {f"part_time_{rule}": rule for rule in m.ALLOWANCES}
# what settlements and provisions need (D4, D8)
DAYS_BELOW = "Days Below"
SETTLEMENT = {
	"severance_base": BASES,
	"yearly_severance": {"Not Paid Yearly": s.NOT_YEARLY, "Final": s.FINAL, "On Account": s.ON_ACCOUNT},
	"service_by": {"Days ÷ 365": s.BY_DAYS, "Months ÷ 12": s.BY_MONTHS, NOT_USED: None},
	"resignation_severance": {DAYS_BELOW: True, NOT_USED: None},
	"death_severance": {DAYS_BELOW: True, NOT_USED: None},
	"eid_base": BASES,
	"leave_pay_base": BASES,
	"leave_above_limit": {"Lapses": s.LAPSES, "Is Paid": s.IS_PAID, NOT_USED: None},
}
# what the documents around the engine do (design 15.9, R9 and R10)
WHOLE_BALANCE, NOT_DEDUCTED = "The Whole Balance Is Deducted", "Not Deducted by the Settlement"
NO_LEAVING_DATE, LAST_DAY_BEFORE = "No Leaving Date", "The Last Day before It as the Leaving Date"
# design 15.4, P5
GROUP_NOT_COUNTED, GROUP_COUNTED = "Not Counted", "Counted unless Severance Was Settled"
PROCESS = {
	"termination_debts": {WHOLE_BALANCE: True, NOT_DEDUCTED: False},
	"suspension_leaving": {NO_LEAVING_DATE: False, LAST_DAY_BEFORE: True},
	"group_service": {GROUP_NOT_COUNTED: False, GROUP_COUNTED: True},
}
PURPOSES = {"Termination": s.TERMINATION, "Yearly": s.YEARLY}
REASONS = {
	"Contract End": law.CONTRACT_END,
	"Resignation": law.RESIGNATION,
	"Dismissal (Art. 27)": law.DISMISSAL,
	"Retirement": law.RETIREMENT,
	"Disability": law.DISABILITY,
	"Death": law.DEATH,
	"Unjustified Dismissal (Art. 165)": law.UNJUSTIFIED_DISMISSAL,
}
SETTLEMENT_KINDS = {"Eid": s.EID_KIND, "Severance": s.SEVERANCE_KIND, "Unused Leave": s.LEAVE_KIND}
QUESTIONS = {
	**SWITCHES,
	**SETTLEMENT,
	**PROCESS,
	**dict.fromkeys(PART_TIME_ALLOWANCES, PART_TIME),
	"holiday_work": {WITH_PREMIUM: True, NOT_USED: None},
}

# design 15.9: a policy from before these questions was calculated with these answers
EARLIER_ANSWERS = {
	"esfand_part": "Each Paid Day Counts 30/29",
	"daily_divisor": "As Monthly Allowances in a Part Month",
	"shortfall_reduces": "The Wage Only",
	"given_status": "Follows the Status on the Last Day",
	"no_insured_days": "Not Insured, with a Note",
	"part_month_brackets": "All Brackets",
	"part_month_days": "Employed Days",
	"overpayment": "Net Pay Recovered by a Deduction Plan",
	"reduction_other_employer": "Applies to It Too",
	"termination_debts": WHOLE_BALANCE,
	"suspension_leaving": NO_LEAVING_DATE,
	"group_service": GROUP_NOT_COUNTED,
}

RULES = {
	"Base Wage": m.BASE,
	"Seniority Base": m.SENIORITY,
	"Housing Allowance": m.HOUSING,
	"Household Goods": m.GOODS,
	"Marriage Allowance": m.MARRIAGE,
	"Child Allowance": m.CHILD,
	"Overtime": m.OVERTIME,
	"Night Work": m.NIGHT,
	"Friday Work": m.FRIDAY,
	"Holiday Work": m.HOLIDAY,
	"Shift Allowance": m.SHIFT,
	"Mission Allowance": m.MISSION,
	"Given Amount": m.GIVEN,
	"Eid": m.EID,
	"Severance": m.SEVERANCE,
	"Unused Leave": m.LEAVE_PAY,
	"Difference of Earlier Months": m.DIFFERENCE,
	"Employee Insurance": m.INSURANCE_EMPLOYEE,
	"Employer Insurance": m.INSURANCE_EMPLOYER,
	"Unemployment Insurance": m.INSURANCE_UNEMPLOYMENT,
	"Salary Tax": m.TAX,
	"Rounding Brought Forward": m.ROUNDING_BROUGHT,
	"Rounding Carried Forward": m.ROUNDING_CARRIED,
}
INSURANCE = {"Insurable": True, "Not Insurable": False}
TAX = {
	"Taxable": m.TAXABLE,
	"Exempt": m.TAX_EXEMPT,
	"Exempt up to the Approved Amount": m.TAX_ALLOWANCE,
	"Eid Limit": m.TAX_EID,
	"Non-Cash Limit": m.TAX_NON_CASH,
}
PART_MONTH = {"As in the Policy": m.FOLLOW_POLICY, "Reduced": m.REDUCE, "Never Reduced": m.NEVER_REDUCE}

# type of the Salary Component a rule needs; every other rule is an earning
DEDUCTION_RULES = (m.INSURANCE_EMPLOYEE, m.TAX, m.ROUNDING_CARRIED)
EMPLOYER_RULES = (m.INSURANCE_EMPLOYER, m.INSURANCE_UNEMPLOYMENT)


def component_type(rule):
	if rule in DEDUCTION_RULES:
		return "Deduction"
	return "Employer Contribution" if rule in EMPLOYER_RULES else "Earning"
