"""Line-by-line check of the student's working ("where did my steps go wrong?").

Rules (kept honest):
- Equation problems: every line of working that is an equation must have the same solution set as the
  original equation. The first line that does not is where things went wrong.
- Expression problems (simplify / expand / factor / evaluate): every line must equal the original expression.
- Derivatives / integrals / limits: only lines that are bare expressions can be judged, and only against the
  final result, so those are reported as 'cannot confirm', never as wrong with certainty.
"""

from __future__ import annotations

import re
from typing import Optional

import sympy as sp

from app.math_engine import parser as P
from app.math_engine.checker import exprs_equivalent
from app.math_engine.fmt import pretty, pretty_set
from app.math_engine.models import Reference

_LEAD = re.compile(r"^\s*(?:line\s*)?\(?\d{1,2}[\.\)]\s+|^\s*(?:=>|⇒|->|→|so|therefore|hence|then|∴)\s*", re.I)


def _clean_lines(text: str) -> list[str]:
    out = []
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            continue
        for _ in range(2):
            s = _LEAD.sub("", s)
        out.append(s.strip())
    return out[:30]


def check_working(ref: Reference, working: str) -> tuple[list[str], Optional[int]]:
    lines = _clean_lines(working)
    if not lines:
        return [], None
    if ref.answer_type == "values" and ref.problem is not None and len(ref.problem.equations) == 1 and ref.finite:
        return _equation_lines(ref, lines)
    if ref.answer_type == "expr" and ref.kind in (P.KIND_SIMPLIFY, P.KIND_EXPAND, P.KIND_FACTOR, P.KIND_EVALUATE):
        return _expression_lines(ref, lines)
    if ref.answer_type in ("expr", "antiderivative") and ref.kind in (P.KIND_DIFF, P.KIND_INTEGRAL):
        return _calculus_lines(ref, lines)
    return ["(Line-by-line checking is not available for this type of problem; only your final answer was checked.)"], None


# --- equations ------------------------------------------------------------------------------------

def _solution_set(eq: sp.Eq, var: sp.Symbol):
    return sp.solveset(eq.lhs - eq.rhs, var, sp.S.Reals)


def _equation_lines(ref: Reference, lines: list[str]) -> tuple[list[str], Optional[int]]:
    var = ref.var
    original = ref.equation
    target = _solution_set(original, var)
    feedback: list[str] = []
    first_bad: Optional[int] = None
    prev_eq: sp.Eq = original
    prev_ok = True
    for i, line in enumerate(lines, 1):
        try:
            eq = P.parse_equation(P.normalize(line))
        except P.ParseError:
            try:
                expr = P.parse_math(P.normalize(line))
                feedback.append(f"Line {i}: “{line}” is not an equation, so I can't check it.")
                continue
            except P.ParseError as exc:
                feedback.append(f"Line {i}: “{line}” — I couldn't read this line ({exc}).")
                continue
        try:
            s = _solution_set(eq, var)
        except Exception:  # noqa: BLE001
            feedback.append(f"Line {i}: “{line}” — I couldn't solve this line to compare it.")
            continue
        same = s == target or _sets_close(s, target)
        if same:
            feedback.append(f"Line {i}: {pretty(eq.lhs)} = {pretty(eq.rhs)}   ✓ still equivalent to the original equation")
            prev_eq = eq
            prev_ok = True
            continue
        if first_bad is None:
            first_bad = i
        reason = _explain_equation_change(prev_eq, eq, var)
        tail = "" if prev_ok else "  (this follows from your earlier mistake)"
        feedback.append(f"Line {i}: {pretty(eq.lhs)} = {pretty(eq.rhs)}   ✗ this does not have the same solutions as the original equation{tail}")
        if reason and prev_ok:
            feedback.append(f"        Compared with {'the line before' if i > 1 else 'the original equation'}: {reason}")
        prev_ok = False
        prev_eq = eq
    return feedback, first_bad


def _sets_close(a, b) -> bool:
    if isinstance(a, sp.FiniteSet) and isinstance(b, sp.FiniteSet) and len(a) == len(b):
        try:
            aa = sorted(float(sp.N(v)) for v in a)
            bb = sorted(float(sp.N(v)) for v in b)
            return all(abs(x - y) < 1e-9 for x, y in zip(aa, bb))
        except (TypeError, ValueError):
            return False
    return False


def _explain_equation_change(prev: sp.Eq, cur: sp.Eq, var) -> Optional[str]:
    try:
        f_prev = sp.expand(prev.lhs - prev.rhs)
        f_cur = sp.expand(cur.lhs - cur.rhs)
        if f_prev == 0:
            return None
        # a constant added/removed on one side only
        diff = sp.simplify(f_cur - f_prev)
        if diff.is_number and diff != 0:
            return f"the two sides differ by {pretty(diff)} from what they should be; you may have added, subtracted or dropped {pretty(diff)} on one side only."
        # a scaling that does not match
        for term in sp.Add.make_args(f_prev):
            flipped = sp.expand(f_prev - 2 * term)
            if _proportional(flipped, f_cur):
                return f"the term {pretty(term)} looks like it changed sign (a term must change sign when it moves to the other side of the equals sign, and only then)."
        for term in sp.Add.make_args(f_prev):
            if term.has(var):
                continue
            dropped = sp.expand(f_prev - term)
            if _proportional(dropped, f_cur):
                return f"the number {pretty(term)} seems to have disappeared."
        diff2 = sp.simplify(f_cur - f_prev)
        return f"the expression (left − right) changed by {pretty(diff2)}, which is not allowed in an equivalent step."
    except Exception:  # noqa: BLE001
        return None


def _proportional(a, b) -> bool:
    if a == 0 or b == 0:
        return a == b
    try:
        ratio = sp.simplify(a / b)
        return ratio.is_number and ratio.is_finite and ratio != 0
    except Exception:  # noqa: BLE001
        return False


# --- expressions ----------------------------------------------------------------------------------

def _expression_lines(ref: Reference, lines: list[str]) -> tuple[list[str], Optional[int]]:
    original = ref.problem.expr
    feedback: list[str] = []
    first_bad: Optional[int] = None
    prev = original
    prev_ok = True
    for i, line in enumerate(lines, 1):
        text = re.sub(r"^\s*=\s*", "", line)
        if text.count("=") >= 1:
            text = text.split("=")[-1]
        try:
            expr = P.parse_math(P.normalize(text))
        except P.ParseError as exc:
            feedback.append(f"Line {i}: “{line}” — I couldn't read this line ({exc}).")
            continue
        if exprs_equivalent(expr, original):
            feedback.append(f"Line {i}: {pretty(expr)}   ✓ equal to the original expression")
            prev, prev_ok = expr, True
            continue
        if first_bad is None:
            first_bad = i
        tail = "" if prev_ok else "  (follows from your earlier mistake)"
        feedback.append(f"Line {i}: {pretty(expr)}   ✗ this is not equal to the original expression{tail}")
        if prev_ok:
            hint = _expression_change_hint(prev, expr)
            if hint:
                feedback.append(f"        Compared with the line before: {hint}")
        prev, prev_ok = expr, False
    return feedback, first_bad


def _expression_change_hint(prev, cur) -> Optional[str]:
    try:
        if exprs_equivalent(cur, -prev):
            return "the whole expression changed sign."
        diff = sp.simplify(cur - prev)
        if diff.is_number and diff != 0:
            return f"it is off by the constant {pretty(diff)}; check a number that was added or dropped."
        ratio = sp.simplify(cur / prev) if prev != 0 else None
        if ratio is not None and ratio.is_number and ratio.is_finite:
            return f"it is {pretty(ratio)} times the previous line; check a factor."
        for term in sp.Add.make_args(sp.expand(prev)):
            if exprs_equivalent(sp.expand(prev) - 2 * term, cur):
                return f"the term {pretty(term)} looks like it changed sign."
        return f"the expression changed by {pretty(diff)}."
    except Exception:  # noqa: BLE001
        return None


# --- calculus -------------------------------------------------------------------------------------

def _calculus_lines(ref: Reference, lines: list[str]) -> tuple[list[str], Optional[int]]:
    feedback: list[str] = []
    first_bad: Optional[int] = None
    x = ref.var
    for i, line in enumerate(lines, 1):
        if "=" in line:
            feedback.append(f"Line {i}: “{line}” — a definition or setup line; I can't judge it.")
            continue
        try:
            expr = P.parse_math(P.normalize(line))
        except P.ParseError as exc:
            feedback.append(f"Line {i}: “{line}” — I couldn't read this line ({exc}).")
            continue
        if ref.kind == P.KIND_DIFF:
            ok = exprs_equivalent(expr, ref.expr)
            what = "equals the correct derivative"
        else:
            try:
                ok = exprs_equivalent(sp.diff(expr, x), ref.equation)
            except Exception:  # noqa: BLE001
                ok = False
            what = "differentiates back to the integrand"
        if ok:
            feedback.append(f"Line {i}: {pretty(expr)}   ✓ {what}")
        else:
            feedback.append(f"Line {i}: {pretty(expr)}   ? does not {what.replace('equals', 'equal').replace('differentiates', 'differentiate')} (it may be an intermediate form I can't verify)")
    return feedback, first_bad
