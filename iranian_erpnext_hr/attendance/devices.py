"""Check-ins from the file of an attendance device (design 12).

Devices write their logs in many layouts; the one read here is the common core of them: the person's number in the device,
the date, the time, and maybe In or Out. The number is the Attendance Device ID of the employee in HRMS.
"""

import csv
import re
from datetime import date, datetime, time, timedelta
from io import BytesIO, StringIO

from frappe import _
from rahparvaz.localization.calendar import from_jalali

from iranian_erpnext_hr.personnel.workbook import western

IN_WORDS = {"in", "ورود", "i", "0"}
OUT_WORDS = {"out", "خروج", "o", "1"}
MOMENT = re.compile(r"(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})(?:[ T]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?$")
CLOCK = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?$")


def lines_of(content, name):
	"""The rows of an Excel or CSV file, as lists of cells."""
	if (name or "").lower().endswith((".xlsx", ".xlsm")):
		from openpyxl import load_workbook

		book = load_workbook(BytesIO(content), read_only=True, data_only=True)
		return [list(row) for row in book.active.iter_rows(values_only=True)]
	text = content.decode("utf-8-sig") if isinstance(content, bytes) else content
	dialect = csv.Sniffer().sniff(text[:2000], delimiters=",;\t") if text.strip() else csv.excel
	return list(csv.reader(StringIO(text), dialect))


def day_of(value):
	"""A date and maybe a time, Jalali or Gregorian: ``(date, time or None)``."""
	if isinstance(value, datetime):
		return value.date(), (value.time() if value.time() != time() else None)
	if isinstance(value, date):
		return value, None
	match = MOMENT.match(western(str(value)).strip())
	if not match:
		raise ValueError(_("{0} is not a date.").format(value))
	year, month, day = (int(part) for part in match.groups()[:3])
	found = from_jalali(year, month, day) if year < 1700 else date(year, month, day)
	moment = time(int(match[4]), int(match[5]), int(match[6] or 0)) if match[4] else None
	return found, moment


def clock_of(value):
	if isinstance(value, time):
		return value
	if isinstance(value, timedelta):
		return (datetime.min + value).time()
	if isinstance(value, datetime):
		return value.time()
	match = CLOCK.match(western(str(value)).strip())
	if not match:
		raise ValueError(_("{0} is not a time.").format(value))
	return time(int(match[1]), int(match[2]), int(match[3] or 0))


def direction(value):
	word = western(str(value or "")).strip().lower()
	if not word:
		return None
	if word in IN_WORDS:
		return "IN"
	if word in OUT_WORDS:
		return "OUT"
	raise ValueError(_("{0} is neither In nor Out.").format(value))


def read(content, name, header=True):
	"""``([(line, device id, moment, IN/OUT/None)], [(line, problem)])``."""
	found, problems = [], []
	for number, cells in enumerate(lines_of(content, name), 1):
		if header and number == 1:
			continue
		cells = [*cells, None, None, None, None]
		if all(cell in (None, "") for cell in cells[:4]):
			continue
		try:
			person = western(str(cells[0] or "")).strip().removesuffix(".0")
			if not person:
				raise ValueError(_("The number of the person is missing."))
			day, moment = day_of(cells[1])
			if cells[2] not in (None, ""):
				moment = clock_of(cells[2])
			if moment is None:
				raise ValueError(_("The time is missing."))
			found.append((number, person, datetime.combine(day, moment), direction(cells[3])))
		except ValueError as error:
			problems.append((number, str(error)))
	return found, problems
