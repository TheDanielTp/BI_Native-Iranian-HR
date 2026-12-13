"""Cut a period on every day on which something changes."""

from datetime import timedelta


def cut(start, end, timelines):
	"""``timelines`` maps a name to ``[(from_date, value), ...]``. Returns ``[(first, last, {name: value}), ...]``.

	A value holds until the next one of its timeline; before the first one it is ``None``. Between two entries of the same day
	the later one in the list counts. Neighbouring days with the same values stay together."""
	timelines = {name: sorted(entries, key=lambda entry: entry[0]) for name, entries in timelines.items()}
	starts = {start}
	for entries in timelines.values():
		starts.update(day for day, _value in entries if start < day <= end)
	pieces = []
	for first in sorted(starts):
		values = {}
		for name, entries in timelines.items():
			values[name] = None
			for day, value in entries:
				if day <= first:
					values[name] = value
		if pieces and pieces[-1][1] == values:
			continue
		pieces.append((first, values))
	ends = [first - timedelta(days=1) for first, _values in pieces[1:]] + [end]
	return [(first, last, values) for (first, values), last in zip(pieces, ends, strict=True)]
