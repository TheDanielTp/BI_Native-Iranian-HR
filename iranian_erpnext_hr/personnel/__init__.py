"""Who works where, since when and on which terms."""

# kinds of Employment Contract
FULL_TIME, PART_TIME, HOURLY = "Full Time", "Part Time", "Hourly"
CONSULTANT, BOARD_MEMBER, LABOUR_SUPPLY, APPRENTICE = (
	"Consultant",
	"Board Member",
	"Labour Supply",
	"Apprentice",
)
FEES = (CONSULTANT, BOARD_MEMBER)

# kinds of Personnel Order
HIRE, YEARLY_RAISE, SENIORITY_STEP, TRANSFER = "Hire", "Yearly Raise", "Seniority Step", "Transfer"
CORRECTION, END = "Correction", "End"
# suspension (design 15.4, P6): the person stays employed, without pay and insured days, until a Return or an End
SUSPENSION, RETURN = "Suspension", "Return to Work"
NO_TERMS = (END, SUSPENSION)

FULL_WEEK, HARD_JOB_WEEK = 44, 36  # Labour Code Arts. 51 and 52
