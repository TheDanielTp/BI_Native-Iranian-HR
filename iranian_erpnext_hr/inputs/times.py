"""Hours as people write them, 10:30, and as the calculation needs them, 630 minutes."""

import re
from datetime import datetime, time, timedelta

from frappe import _

from iranian_erpnext_hr.personnel.workbook import western


def minutes(value):
	"""A whole number is hours. 10.5 is refused: it can mean half past ten or ten hours and five minutes."""
	if value in (None, ""):
		return 0
	if isinstance(value, timedelta):
		return round(value.total_seconds() / 60)
	if isinstance(value, time):
		return value.hour * 60 + value.minute
	if isinstance(value, datetime):  # how Excel shows 24 hours and more
		return round((value - datetime(1899, 12, 30)).total_seconds() / 60)
	text = western(value).strip()
	if re.fullmatch(r"\d+(\.0+)?", text):
		return int(float(text)) * 60
	match = re.fullmatch(r"(\d+):([0-5]\d)(:00)?", text)
	if not match:
		raise ValueError(_("{0} is not a time. Write hours and minutes, for example 10:30.").format(value))
	return int(match[1]) * 60 + int(match[2])


def clock(value):
	return f"{value // 60}:{value % 60:02}" if value else ""
