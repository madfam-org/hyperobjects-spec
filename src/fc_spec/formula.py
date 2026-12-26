"""The soft pack's formula: the core's expression dialect plus calls.

A number slot of a soft node is a plain number, a core ``{"expr"}``, a number socket
(``{"input": "n1"}``) or a formula over any of those. The formula is needed where the core
dialect stops: it can call the functions drafting uses (``sin``, ``sqrt``, ``round``) and
it can read a measured value, which no core expression can. Its operands are named ``a``,
``b``, ``c`` ... in the order the slot lists them, so nothing it reads is hidden from the
core's checks.

Values are Python's, because the program is: ``round`` rounds halves to even, ``%`` and
``floordiv`` take the divisor's sign, and only the chosen side of ``?:`` is evaluated.
"""

from __future__ import annotations

import re
import string

#: function -> (fewest operands, most operands, the Python it becomes)
FUNCTIONS = {
    "min": (2, 16, "min"), "max": (2, 16, "max"), "abs": (1, 1, "abs"),
    "round": (1, 2, "round"), "float": (1, 1, "float"),
    "floor": (1, 1, "math.floor"), "ceil": (1, 1, "math.ceil"), "trunc": (1, 1, "int"),
    "floordiv": (2, 2, "_floordiv"), "pow": (2, 2, "pow"),
    "sqrt": (1, 1, "math.sqrt"), "hypot": (2, 2, "math.hypot"),
    "sin": (1, 1, "math.sin"), "cos": (1, 1, "math.cos"), "tan": (1, 1, "math.tan"),
    "asin": (1, 1, "math.asin"), "acos": (1, 1, "math.acos"), "atan": (1, 1, "math.atan"),
    "atan2": (2, 2, "math.atan2"), "radians": (1, 1, "math.radians"),
    "degrees": (1, 1, "math.degrees"), "exp": (1, 1, "math.exp"), "log": (1, 1, "math.log"),
}
MAX_FORMULA_LENGTH = 1024
#: Operand names, in slot order: a..z, then a1..z1. One slot takes at most 52.
OPERANDS = (*string.ascii_lowercase, *(f"{c}1" for c in string.ascii_lowercase))

_TOKEN = re.compile(
    r"\s*(?:(?P<number>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)|(?P<name>[A-Za-z_]\w*)"
    r"|(?P<op>&&|\|\||<=|>=|==|!=|[-+*/%<>!?:(),]))"
)
_COMPARE = ("<=", ">=", "==", "!=", "<", ">")


class FormulaError(ValueError):
    """A formula the pack cannot read. The message says where."""


class _Parser:
    def __init__(self, text: str, operands: int):
        if not isinstance(text, str) or not text.strip():
            raise FormulaError("a formula is a non-empty string")
        if len(text) > MAX_FORMULA_LENGTH:
            raise FormulaError(f"a formula has at most {MAX_FORMULA_LENGTH} characters")
        self.text, self.at, self.tokens = text, 0, []
        self.names = OPERANDS[:operands]
        self.read: set[str] = set()
        position = 0
        while text[position:].strip():
            match = _TOKEN.match(text, position)
            if not match:
                raise FormulaError(f"cannot read {text[position:].strip()[:12]!r} in a formula")
            self.tokens.append((match.lastgroup, match.group(match.lastgroup)))
            position = match.end()
        self.tokens.append(("end", ""))

    def take(self, *values):
        kind, value = self.tokens[self.at]
        if kind == "op" and value in values:
            self.at += 1
            return value
        return None

    def expect(self, value):
        if not self.take(value):
            raise FormulaError(f"expected {value!r} in {self.text!r}")

    def parse(self) -> str:
        out = self.choice()
        if self.tokens[self.at][0] != "end":
            raise FormulaError(f"unexpected {self.tokens[self.at][1]!r} in {self.text!r}")
        return out

    def choice(self):
        condition = self.either()
        if not self.take("?"):
            return condition
        yes = self.choice()
        self.expect(":")
        return f"({yes} if {condition} else {self.choice()})"

    def _chain(self, below, operators, words=None):
        left = below()
        while op := self.take(*operators):
            left = f"({left} {(words or {}).get(op, op)} {below()})"
        return left

    def either(self):
        return self._chain(self.both, ("||",), {"||": "or"})

    def both(self):
        return self._chain(self.compare, ("&&",), {"&&": "and"})

    def compare(self):
        return self._chain(self.sum, _COMPARE)

    def sum(self):
        return self._chain(self.product, ("+", "-"))

    def product(self):
        return self._chain(self.sign, ("*", "/", "%"))

    def sign(self):
        op = self.take("-", "+", "!")
        if op:
            return f"({'not ' if op == '!' else op}{self.sign()})"
        return self.atom()

    def atom(self):
        kind, value = self.tokens[self.at]
        self.at += 1
        if kind == "number":
            return value
        if kind == "op" and value == "(":
            inner = self.choice()
            self.expect(")")
            return inner
        if kind != "name":
            raise FormulaError(f"expected a value in {self.text!r}")
        if self.take("("):
            if value not in FUNCTIONS:
                raise FormulaError(f"unknown function {value!r}")
            fewest, most, python = FUNCTIONS[value]
            arguments = [self.choice()]
            while self.take(","):
                arguments.append(self.choice())
            self.expect(")")
            if not fewest <= len(arguments) <= most:
                raise FormulaError(f"{value} takes {fewest} to {most} values")
            return f"{python}({', '.join(arguments)})"
        if value not in self.names:
            raise FormulaError(f"{value!r} is not an operand of {self.text!r}")
        self.read.add(value)
        return f"{{{value}}}"


def formula_to_python(text: str, operands: list[str]) -> str:
    """The Python for ``text`` with each operand's own Python in its place."""
    if len(operands) > len(OPERANDS):
        raise FormulaError(f"a formula takes at most {len(OPERANDS)} operands")
    parser = _Parser(text, len(operands))
    template = parser.parse()
    idle = [n for n in parser.names if n not in parser.read]
    if idle:
        raise FormulaError(f"operand {idle[0]!r} is never read by {text!r}")
    return template.format(**dict(zip(parser.names, (f"({o})" for o in operands), strict=True)))


__all__ = ["FUNCTIONS", "FormulaError", "MAX_FORMULA_LENGTH", "OPERANDS", "formula_to_python"]
