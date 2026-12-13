"""From exact fractions to whole rials."""

import math
from fractions import Fraction

NEAREST, UP, DOWN = "nearest", "up", "down"


def to_rial(value, method=NEAREST):
	value = Fraction(value)
	if method == NEAREST:
		# half away from zero, so that a correction mirrors what it corrects
		whole = math.floor(abs(value) + Fraction(1, 2))
		return whole if value >= 0 else -whole
	if method == UP:
		return math.ceil(value)
	if method == DOWN:
		return math.floor(value)
	raise ValueError(f"Unknown rounding: {method}")


def split(total, weights):
	"""Split whole rials by weights. The last part with a weight is the rest, so the parts always add up."""
	whole = sum(weights, Fraction(0))
	if not whole:
		raise ValueError("Nothing to split by")
	last = max(index for index, weight in enumerate(weights) if weight)
	parts = [to_rial(Fraction(total) * weight / whole) if weight else 0 for weight in weights]
	parts[last] = total - sum(part for index, part in enumerate(parts) if index != last)
	return parts
