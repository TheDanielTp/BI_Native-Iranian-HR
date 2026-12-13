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
