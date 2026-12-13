"""One line in words: what was multiplied with what. The texts are English templates; the caller translates them."""

from fractions import Fraction

from iranian_erpnext_hr.engine import model as m

BY_INPUTS = {
	"days": "{days} days × {amount}",
	"hours": "{hours} hours × {amount}",
	"share": "{amount} a month × {share} of the month",
	"child": "{children} children: {amount} a month × {share} of the month",
	"hour_premium": "{hours} hours × ({base} a day ÷ {hours_in_day} hours) × {factor}",
	"shift": "{days} days × {base} × {factor}",
	"insurance": "{rate} of {base}: {of_workshop} for the whole workshop",
	"relief": "{rate} of {base}, less a relief of {relief}: {of_workshop} for the whole workshop",
	"tax": "Tax on {taxable} for {months} months, less {withheld} already withheld",
	"difference": "Difference of {month}: {corrects}",
	"due": "Due: {due} ({reference})",
	"source": "From {source}",
	"amount": "Given amount",
	m.ROUNDING_BROUGHT: "Rounding of the previous month",
	m.ROUNDING_CARRIED: "Carried to the next month, so that the payment is a round amount",
}


def template_of(line):
	inputs = line.inputs
	if line.rule in (m.TAX, m.DIFFERENCE, m.CHILD, m.SHIFT, m.ROUNDING_BROUGHT, m.ROUNDING_CARRIED):
		return line.rule
	if "rate" in inputs:
		return "relief" if inputs.get("relief") and line.rule == m.INSURANCE_EMPLOYER else "insurance"
	if "hours_in_day" in inputs:
		return "hour_premium"
	return next((key for key in ("days", "hours", "share", "due", "source") if key in inputs), "amount")


def explain(line, translate=str):
	month = "{}/{:02}".format(*line.month) if line.month else ""
	values = {
		key: show(value * 100) + "%" if key in ("rate", "relief") else show(value)
		for key, value in line.inputs.items()
	}
	return translate(BY_INPUTS[template_of(line)]).format(**{"month": month, **values})


def show(value):
	"""Whole numbers with separators, others exactly: as a short decimal if there is one, otherwise as a fraction."""
	if isinstance(value, str):
		return value
	value = Fraction(value)
	if value.denominator == 1:
		return f"{value.numerator:,}"
	if 10**6 % value.denominator == 0:
		return f"{float(value):,.6f}".rstrip("0")
	return f"{value.numerator:,}/{value.denominator:,}"
