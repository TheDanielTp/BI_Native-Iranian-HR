"""The Iranian bank account number (شبا): IR and 24 digits, with two check digits."""

from rahparvaz.party_identity.checks import digits


def normalise(value):
	"""``IR`` and the digits, whatever separators or digits were typed. A number of another country is left as it is."""
	text = str(value or "").strip().upper()
	letters = "".join(ch for ch in text if "A" <= ch <= "Z")
	return "IR" + digits(text) if letters in ("", "IR") and digits(text) else text


def is_valid(value):
	number = digits(value)
	return value == "IR" + number and len(number) == 24 and int(number[2:] + "1827" + number[:2]) % 97 == 1
