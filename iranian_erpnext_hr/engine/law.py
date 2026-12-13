"""Rates that the Labour Code itself fixes. What changes from year to year is in the parameter sets."""

from fractions import Fraction

from iranian_erpnext_hr.engine import model as m

PREMIUMS = {
	m.OVERTIME: Fraction(140, 100),  # Art. 59
	m.NIGHT: Fraction(35, 100),  # Art. 58
	m.FRIDAY: Fraction(40, 100),  # Art. 62, with another rest day
}
SHIFTS = {  # Art. 56
	m.MORNING_EVENING: Fraction(10, 100),
	m.ALL_THREE: Fraction(15, 100),
	m.WITH_NIGHT: Fraction(225, 1000),
}
LIMITED_DEDUCTION = Fraction(1, 4)  # Art. 44
LEAVE_CARRIED = 9  # days of yearly leave that can be carried to the next year, Art. 66

# days of the daily base for each year of service when work ends, by the reason; resignation and death are decision D4
CONTRACT_END, DISMISSAL, RETIREMENT, DISABILITY, UNJUSTIFIED_DISMISSAL = (
	"contract_end",
	"dismissal",
	"retirement",
	"disability",
	"unjustified_dismissal",
)
RESIGNATION, DEATH = "resignation", "death"
SEVERANCE_DAYS = {
	CONTRACT_END: 30,  # Art. 24
	DISMISSAL: 30,  # Art. 27
	RETIREMENT: 30,  # Art. 31
	DISABILITY: 60,  # Art. 32
	UNJUSTIFIED_DISMISSAL: 45,  # Arts. 20, 165
}
