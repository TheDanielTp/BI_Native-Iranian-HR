"""Journal Entries of payroll documents (design 9.1).

Rows are added up by account, party, cost center, project and Tafsili values. People are put into vouchers of at most
``MAX_ROWS`` rows, so ERPNext never queues one, and each person's rows balance, so every voucher balances on its own.
A voucher is made, checked and cancelled only through the payroll document that made it.

A date in a period that accounting has made permanent, or in a year whose closing voucher is posted, is refused by rahparvaz
unless the user may change it and gives a reason (design 15.4, I1). The document's ``lock_reason`` is that reason; the date
is never moved to an open day.
"""

import json
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import cint, strip_html

from iranian_erpnext_hr.personnel import guarantees

MAX_ROWS = 90
SOURCE_TYPE, SOURCE_NAME = "ir_payroll_doctype", "ir_payroll_document"


class Rows:
	"""Voucher rows, added up by their key."""

	def __init__(self):
		self.rows = {}

	def add(self, target, debit, credit, cost_center=None, project=None, layers=(), what=None):
		key = (target.account, target.party_type, target.party, cost_center, project, tuple(layers))
		row = self.rows.setdefault(key, frappe._dict(debit=0, credit=0, what=[]))
		row.debit += debit
		row.credit += credit
		if what and what not in row.what:
			row.what.append(what)

	def merged(self, other):
		rows = Rows()
		for source in (self, other):
			for key, row in source.rows.items():
				target = rows.rows.setdefault(key, frappe._dict(debit=0, credit=0, what=[]))
				target.debit += row.debit
				target.credit += row.credit
				target.what += [what for what in row.what if what not in target.what]
		return rows

	def __len__(self):
		return sum(1 for row in self.rows.values() if row.debit != row.credit)

	def totals(self):
		return sum(row.debit for row in self.rows.values()), sum(row.credit for row in self.rows.values())

	def lines(self):
		"""Sorted rows, each on one side: debit and credit of the same key are netted."""

		def order(item):
			key, row = item
			return row.credit > row.debit, tuple("" if value is None else value for value in key[:5]), key[5]

		for key, row in sorted(self.rows.items(), key=order):
			net = row.debit - row.credit
			if not net:
				continue
			account, party_type, party, cost_center, project, layers = key
			yield frappe._dict(
				account=account,
				party_type=party_type,
				party=party,
				cost_center=cost_center,
				project=project,
				debit=max(net, 0),
				credit=max(-net, 0),
				layers=dict(layers),
				description=", ".join(row.what[:3]) + (" …" if len(row.what) > 3 else ""),
			)


def group(people):
	"""Vouchers from the rows of each person: [Rows], none longer than ``MAX_ROWS``."""
	vouchers, current = [], Rows()
	for rows in people:
		joined = current.merged(rows)
		if current.rows and len(joined) > MAX_ROWS:
			vouchers.append(current)
			joined = Rows().merged(rows)
		current = joined
	if current.rows:
		vouchers.append(current)
	return vouchers


# ---- Tafsili


class Tafsili:
	"""Tafsili values a row needs that ERPNext cannot derive itself: the person on an account that takes no party.

	The company's own Tafsili rules decide; an account without layers gets none (design 4.5).
	"""

	def __init__(self, company):
		self.company = company
		self.cache = {}
		try:
			from rahparvaz.tafsili import completion, settings
			from rahparvaz.tafsili import layers as rules
		except ImportError:
			self.columns = []
			return
		self.completion, self.rules = completion, rules
		self.columns = settings.layer_fieldnames()
		self.directory = completion.DbDirectory()

	def values(self, target, employee, cost_center=None, project=None):
		"""((column, leaf), ...) and a problem message or None."""
		if not self.columns or target.party_type == "Employee":
			return (), None
		layers = self.rules.get_layers(target.account)
		if not layers:
			return (), None
		context = {"cost_center": cost_center, "project": project}
		if target.party:
			context.update(party_type=target.party_type, party=target.party)
		else:
			context.update(party_type="Employee", party=employee)
		key = (target.account, tuple(sorted(context.items())))
		if key not in self.cache:
			result = self.completion.complete(
				self.directory,
				self.company,
				target.account,
				layers,
				{},
				context,
				stage=self.completion.STAGE_A,
			)
			values = tuple(
				(self.columns[number - 1], leaf) for number, leaf in sorted(result.values.items()) if leaf
			)
			self.cache[key] = values, result.problem and result.problem.message
		return self.cache[key]


# rahparvaz collects the nature control's warnings of a voucher in this list of its flags when the caller gives one
NATURE_WARNINGS = "rahparvaz_nature_warnings"


# ---- Locked periods


def locked(company, day):
	"""Why rahparvaz refuses a posting on ``day``, or None (also when rahparvaz has no locked periods)."""
	try:
		from rahparvaz.register import core, lock
	except ImportError:
		return None
	if not (company and day) or not core.enabled():
		return None
	return lock.why_locked(company, day)


def may_post_locked():
	try:
		from rahparvaz.register import status
	except ImportError:
		return False
	return status.may_change()


def changer_role():
	try:
		from rahparvaz.register import status
	except ImportError:
		return ""
	return status.changer_role()


@contextmanager
def reason_of(source):
	"""While vouchers of ``source`` are made or cancelled, its reason for a locked period goes to rahparvaz."""
	reason = ((source and source.get("lock_reason")) or "").strip()
	before = frappe.flags.get("register_reason")
	if reason and may_post_locked():
		frappe.flags.register_reason = reason
	try:
		yield
	finally:
		frappe.flags.register_reason = before


def lock_problem(source, day):
	"""A problem when ``day`` is locked and ``source`` cannot post there, else None."""
	why = locked(source.company, day)
	if not why:
		return None
	if not may_post_locked():
		return _("{0} Only {1} can post there, with a reason.").format(why, _(changer_role()))
	if not (source.get("lock_reason") or "").strip():
		return _("{0} Give the reason for posting or cancelling in a locked period.").format(why)
	return None


# ---- Journal Entries


def journal_entries(source, vouchers, posting_date, remark, warnings=None):
	"""Make and submit one Journal Entry per voucher, all of them or none; returns their names. ``warnings`` collects
	rahparvaz's nature warnings instead of showing them (design 15.4, I3)."""
	problem = lock_problem(source, posting_date)
	if problem:
		frappe.throw(problem, title=_("Locked Period"))
	frappe.db.savepoint("payroll_vouchers")
	try:
		with reason_of(source):
			return [
				make(
					source,
					rows,
					posting_date,
					remark if len(vouchers) == 1 else f"{remark} ({number}/{len(vouchers)})",
					warnings,
				)
				for number, rows in enumerate(vouchers, start=1)
			]
	except Exception:
		frappe.db.rollback(save_point="payroll_vouchers")
		raise


def make(source, rows, posting_date, remark, warnings=None):
	entry = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"voucher_type": "Journal Entry",
			"company": source.company,
			"posting_date": posting_date,
			"user_remark": remark,
			SOURCE_TYPE: source.doctype,
			SOURCE_NAME: source.name,
			"accounts": [
				{
					"account": row.account,
					"party_type": row.party_type,
					"party": row.party,
					"cost_center": row.cost_center,
					"project": row.project,
					"debit_in_account_currency": row.debit,
					"credit_in_account_currency": row.credit,
					"user_remark": row.description,
					**row.layers,
				}
				for row in rows
			],
		}
	)
	entry.flags.from_payroll = True
	if warnings is not None:
		entry.flags[NATURE_WARNINGS] = warnings
	entry.insert()
	entry.submit()
	return entry.name


def check(source, vouchers, posting_date, remark, warnings=None):
	"""Make every voucher inside a savepoint and roll it back: the problems of all of them, by voucher and row. ``warnings``
	gets what rahparvaz's nature control would only warn about (design 15.4, I3); they do not stop the posting."""
	problem = lock_problem(source, posting_date)
	if problem:
		return [problem]  # every voucher would be refused for it, which would hide anything else
	problems = []
	for number, rows in enumerate(vouchers, start=1):
		found = []
		with rolled_back():
			try:
				journal_entries(source, [rows], posting_date, remark, found)
			except Exception as error:
				problems.append(describe(number, rows, error))
		if warnings is not None:
			warnings += [_("Voucher {0}, warning: {1}").format(number, strip_html(row[-1])) for row in found]
	return problems


def describe(number, rows, error):
	text = strip_html(str(error)) or type(error).__name__
	row = cint(next(iter(word for word in text.replace("#", " ").split() if word.isdigit()), 0))
	if "Row" in text and 0 < row <= len(rows):
		line = rows[row - 1]
		text += " — " + ", ".join(filter(None, (line.account, line.party, line.description)))
	return _("Voucher {0}: {1}").format(number, text)


@contextmanager
def rolled_back():
	name = "payroll_check"
	frappe.db.savepoint(name)
	messages = list(frappe.local.message_log)
	try:
		yield
	finally:
		frappe.db.rollback(save_point=name)
		frappe.local.message_log = messages
		frappe.clear_document_cache("Journal Entry")


def refuse_locked_cancel(source, names):
	"""``before_cancel`` of a payroll document: its vouchers in a locked period need the changer's reason."""
	for day in {frappe.db.get_value("Journal Entry", name, "posting_date") for name in names if name}:
		problem = lock_problem(source, day)
		if problem:
			frappe.throw(problem, title=_("Locked Period"))


def cancel(names, source=None):
	"""Cancel the vouchers of a payroll document, the last one first."""
	with reason_of(source):
		for name in reversed(names):
			if frappe.db.get_value("Journal Entry", name, "docstatus") == 1:
				entry = frappe.get_doc("Journal Entry", name)
				entry.flags.from_payroll = True
				entry.cancel()


def refuse_own_cancel(doc, method=None):
	"""Journal Entry ``before_cancel``: a payroll voucher is cancelled through the document that made it."""
	# a voucher of a guarantee is accounting's own: it only refers to the guarantee
	if doc.get(SOURCE_TYPE) == guarantees.GUARANTEE:
		return
	if doc.get(SOURCE_NAME) and not doc.flags.get("from_payroll"):
		frappe.throw(
			_("{0} was made by {1} {2}: cancel it there.").format(
				doc.name, _(doc.get(SOURCE_TYPE)), doc.get(SOURCE_NAME)
			)
		)


def as_rows(vouchers):
	"""The voucher rows for the table of a payroll document."""
	rows = []
	for number, voucher in enumerate(vouchers, start=1):
		for line in voucher:
			rows.append(
				{**line, "voucher": number, "layers": json.dumps(line.layers) if line.layers else None}
			)
	return rows
