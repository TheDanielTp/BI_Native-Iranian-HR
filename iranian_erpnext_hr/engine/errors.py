"""A calculation that cannot be done stops. Nothing is assumed to be zero."""


class CalculationError(Exception):
	"""``message`` is an English template and ``values`` fill it in, so that the caller can translate it."""

	def __init__(self, message, *values):
		self.message = message
		self.values = values
		super().__init__(message.format(*values))
