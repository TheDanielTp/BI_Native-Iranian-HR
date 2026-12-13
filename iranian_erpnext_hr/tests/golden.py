"""Reads the worked cases in ``cases/``. No site is needed.

``common.json`` is one person's ordinary month and how each amount is worked out by hand. A case changes some values of it
and gives the working of the amounts that change. ``expect`` is the whole result in rials. The test compares the engine with
``expect`` and the working with ``expect``, so the engine never checks itself.

In a working, numbers are exact. ``r`` rounds half up to the rial, ``up`` and ``down`` round to whole rials.
"""

import ast
import copy
import json
import math
from fractions import Fraction
from pathlib import Path

CASES = Path(__file__).parent / "cases"
FUNCTIONS = {
	"r": lambda value: math.floor(value + Fraction(1, 2)),
	"up": math.ceil,
	"down": math.floor,
	"min": min,
	"max": max,
}


def read(name):
	return json.loads((CASES / name).read_text(encoding="utf-8"))


def common():
	return read("common.json")


def cases():
	for path in sorted(CASES.glob("*.json")):
		if path.name != "common.json":
			for case in read(path.name):
				yield path.stem, case


def snapshot_of(case, base):
	data = copy.deepcopy(base["snapshot"])
	for path, value in case.get("set", {}).items():
		*parents, last = path.split(".")
		target = data
		for key in parents:
			target = target[int(key)] if isinstance(target, list) else target[key]
		target[int(last) if isinstance(target, list) else last] = value
	return data


def work_out(case, base):
	"""Every amount of the working; names in capitals are pay items, the others are steps on the way."""
	formulas = {**base["working"], **case.get("working", {})}
	values = {}

	def value_of(name):
		if name not in values:
			values[name] = Fraction(evaluate(formulas[name]))
		return values[name]

	class Exact(ast.NodeTransformer):
		def visit_Constant(self, node):
			return ast.Call(ast.Name("Fraction", ast.Load()), [ast.Constant(str(node.value))], [])

		def visit_Name(self, node):
			if node.id in FUNCTIONS:
				return node
			return ast.Call(ast.Name("value_of", ast.Load()), [ast.Constant(node.id)], [])

	def evaluate(formula):
		tree = ast.fix_missing_locations(Exact().visit(ast.parse(formula, mode="eval")))
		return eval(compile(tree, formula, "eval"), {"Fraction": Fraction, "value_of": value_of, **FUNCTIONS})

	for name in formulas:
		value_of(name)
	return values


def items_of(values):
	"""Only the pay items that have an amount."""
	return {name: int(value) for name, value in values.items() if name.isupper() and value}
