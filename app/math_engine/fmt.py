"""Turning SymPy objects into readable text (and back-parseable canonical text)."""

from __future__ import annotations

import re

import sympy as sp
from sympy.sets.sets import Set

_SUPERSCRIPT = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


def canon(obj) -> str:
    """Canonical SymPy string. Round-trips through the parser (log base 10 is not preserved)."""
    return sp.sstr(obj)


def pretty(obj) -> str:
    """Human-readable single-line text: x^2 - 5x + 6, √2/2, π/6, ln(x)."""
    if isinstance(obj, Set):
        return pretty_set(obj)
    if isinstance(obj, (list, tuple)):
        return ", ".join(pretty(o) for o in obj)
    s = sp.sstr(obj)
    return _beautify(s)


def _beautify(s: str) -> str:
    s = s.replace("**", "^")
    s = re.sub(r"sqrt\(", "√(", s)
    s = re.sub(r"\bpi\b", "π", s)
    s = re.sub(r"\boo\b", "∞", s)
    s = re.sub(r"\bexp\(([^()]*)\)", r"e^(\1)", s)
    s = re.sub(r"\bE\b", "e", s)
    s = re.sub(r"\blog\(", "ln(", s)
    s = re.sub(r"\bI\b", "i", s)
    # 2*x -> 2x, 3*(x+1) -> 3(x+1), 2*π -> 2π, x*(x+1) -> x(x+1)
    s = re.sub(r"(?<![\w^.])(\d+(?:\.\d+)?)\*(?=[A-Za-zπ√(])", r"\1", s)
    s = re.sub(r"(?<=[A-Za-zπ)])\*(?=\()", "", s)
    s = s.replace("*", "·")
    s = s.replace("√(", "√(")
    # tidy simple √(n) -> √n
    s = re.sub(r"√\((\d+|[a-z])\)", r"√\1", s)
    return s


def pretty_unordered(expr) -> str:
    """Like pretty(), but keeps the order the terms were built in (for showing working)."""
    return _beautify(sp.sstr(expr, order="none"))


def pretty_eq(lhs, rhs) -> str:
    return f"{pretty(lhs)} = {pretty(rhs)}"


def _bound(b) -> str:
    return pretty(b)


def pretty_set(s: Set) -> str:
    if s == sp.S.Reals:
        return "all real numbers"
    if s == sp.S.EmptySet:
        return "no real solution (∅)"
    if isinstance(s, sp.Interval):
        left = "(" if s.left_open else "["
        right = ")" if s.right_open else "]"
        return f"{left}{_bound(s.start)}, {_bound(s.end)}{right}"
    if isinstance(s, sp.Union):
        parts = sorted(s.args, key=lambda a: _sort_key(a))
        return " ∪ ".join(pretty_set(p) for p in parts)
    if isinstance(s, sp.FiniteSet):
        items = sorted(s.args, key=lambda a: _num_key(a))
        return "{" + ", ".join(pretty(i) for i in items) + "}"
    return _beautify(sp.sstr(s))


def _num_key(a):
    try:
        return float(sp.N(a))
    except (TypeError, ValueError):
        return 0.0


def _sort_key(a):
    try:
        if isinstance(a, sp.Interval):
            return _num_key(a.start) if a.start.is_finite else -1e300
        if isinstance(a, sp.FiniteSet):
            return _num_key(a.args[0]) if a.args else 0.0
    except Exception:  # noqa: BLE001
        pass
    return 0.0


def pretty_relation(var, op: str, value) -> str:
    return f"{pretty(var)} {op} {pretty(value)}"


def sup(n: int) -> str:
    return str(n).translate(_SUPERSCRIPT)
