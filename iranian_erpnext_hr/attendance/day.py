"""What the clock says about one day of one person. Nothing here reads the database."""

from dataclasses import dataclass
from datetime import datetime, time, timedelta

NIGHT_FROM, NIGHT_TO = time(22), time(6)  # Labour Code Art. 53: night work is done between 22:00 and 06:00
MORNING, EVENING, NIGHT = "Morning", "Evening", "Night"


@dataclass(frozen=True)
class Shift:
	start: datetime
	end: datetime  # after the start: the next day for a shift that passes midnight
	period: str | None = None  # Morning, Evening or Night, for the premium of rotating shifts (Art. 56)
	late_grace: int = 0  # minutes
	early_grace: int = 0

	@property
	def minutes(self):
		return whole_minutes(self.end - self.start)


@dataclass(frozen=True)
class Clocked:
	"""Minutes of one day."""

	worked: int = 0
	overtime: int = 0  # outside the shift on a working day
	night: int = 0
	shortfall: int = 0  # of the shift, not worked and not excused


def whole_minutes(delta):
	return max(0, int(delta.total_seconds() // 60))


def overlap(start, end, other_start, other_end):
	return whole_minutes(min(end, other_end) - max(start, other_start))


def night_minutes(start, end):
	total, day = 0, start.date() - timedelta(days=1)
	while datetime.combine(day, NIGHT_FROM) < end:
		total += overlap(
			start, end, datetime.combine(day, NIGHT_FROM), datetime.combine(day + timedelta(days=1), NIGHT_TO)
		)
		day += timedelta(days=1)
	return total


def spans(times):
	"""Check-ins in order, taken in pairs: in, out, in, out. A last one without its pair is left out and reported."""
	times = sorted(times)
	pairs = [(times[index], times[index + 1]) for index in range(0, len(times) - 1, 2)]
	return pairs, len(times) % 2 == 1


def clocked(worked_spans, shift=None, excused=0, rest_day=False):
	"""The minutes of a day. ``excused`` is what hourly leave or half a day of paid leave covers of the shift.

	On a rest day or holiday everything worked counts as work on that day and nothing else. Without a shift only the
	worked and night minutes are known.
	"""
	worked = sum(whole_minutes(end - start) for start, end in worked_spans)
	night = sum(night_minutes(start, end) for start, end in worked_spans)
	if rest_day or not shift:
		return Clocked(worked=worked, night=night)
	inside = sum(overlap(start, end, shift.start, shift.end) for start, end in worked_spans)
	late = whole_minutes(min(worked_spans)[0] - shift.start) if worked_spans else 0
	early = whole_minutes(shift.end - max(end for _start, end in worked_spans)) if worked_spans else 0
	forgiven = (late if 0 < late <= shift.late_grace else 0) + (
		early if 0 < early <= shift.early_grace else 0
	)
	shortfall = max(0, shift.minutes - inside - excused - forgiven)
	return Clocked(worked=worked, overtime=worked - inside, night=night, shortfall=shortfall)


ROTATIONS = {
	frozenset((MORNING, EVENING)): "Morning and Evening",
	frozenset((MORNING, EVENING, NIGHT)): "Morning, Evening and Night",
	frozenset((MORNING, NIGHT)): "Night with Morning or Evening",
	frozenset((EVENING, NIGHT)): "Night with Morning or Evening",
}


def rotation(periods):
	"""The shift pattern of the work summary from the parts of the day a person worked in, or None if they did not
	rotate."""
	return ROTATIONS.get(frozenset(period for period in periods if period))
