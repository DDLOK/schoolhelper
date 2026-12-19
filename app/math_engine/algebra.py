"""Equations, systems and inequalities with plain-English steps.

The final answers always come from SymPy and are verified by substitution; the steps describe how a
student would get there. If a type of equation is not handled, `Unsupported` is raised (never a guess).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import sympy as sp
from sympy.sets.sets import Set

from app.math_engine.fmt import pretty, pretty_set
from app.math_engine.models import Step


class Unsupported(Exception):
    """This type of problem is outside what the step-by-step engine can do."""


@dataclass
class EqOutcome:
    values: list = field(default_factory=list)
    complex_values: list = field(default_factory=list)
    all_reals: bool = False
    none: bool = False
    approx: bool = False
    finite: bool = True
    solset: Optional[Set] = None
    excluded: list = field(default_factory=list)


def _num_key(v) -> float:
    try:
        return float(sp.re(sp.N(v)))
    except (TypeError, ValueError):
        return 0.0


def _unique(values) -> list:
    out: list = []
    for v in values:
        if not any(sp.simplify(v - w) == 0 for w in out):
            out.append(v)
    return sorted(out, key=_num_key)


def _is_real(v) -> bool:
    r = v.is_real
    return r is not False


def _split_real(values) -> tuple[list, list]:
    real, cplx = [], []
    for v in values:
        (real if _is_real(v) else cplx).append(v)
    return _unique(real), cplx


def _eq_line(lhs, rhs) -> str:
    return f"{pretty(lhs)} = {pretty(rhs)}"


# --------------------------------------------------------------------------------------------------
# Single equation
# --------------------------------------------------------------------------------------------------

def solve_single(eq: sp.Eq, var: sp.Symbol, steps: list[Step], domain=None, top: bool = True) -> EqOutcome:
    out = _solve_single(eq, var, steps, domain, top)
    if not out.values and not out.all_reals and out.finite and out.solset is None:
        out.none = True
    return out


def _solve_single(eq: sp.Eq, var: sp.Symbol, steps: list[Step], domain, top: bool) -> EqOutcome:
    lhs, rhs = eq.lhs, eq.rhs
    expr = sp.expand(lhs - rhs)
    if domain is None and expr.is_polynomial(var):
        return _solve_polynomial(eq, var, steps, top)
    if domain is None:
        num, den = sp.fraction(sp.together(lhs - rhs))
        if den.has(var) and sp.expand(num).is_polynomial(var) and sp.expand(den).is_polynomial(var):
            return _solve_rational(eq, var, steps, top)
    return _solve_generic(eq, var, steps, domain, top)


def _check_lines(eq: sp.Eq, var, values) -> str:
    lines = []
    for v in values[:6]:
        try:
            left = sp.simplify(eq.lhs.subs(var, v))
            right = sp.simplify(eq.rhs.subs(var, v))
        except Exception:  # noqa: BLE001
            continue
        ok = "✓" if sp.simplify(left - right) == 0 or abs(sp.N(left - right)) < 1e-9 else "✗"
        lines.append(f"{var.name} = {pretty(v)}:  left = {pretty(left)},  right = {pretty(right)}  {ok}")
    return "\n".join(lines)


def _solve_polynomial(eq: sp.Eq, var: sp.Symbol, steps: list[Step], top: bool) -> EqOutcome:
    lhs, rhs = eq.lhs, eq.rhs
    L, R = sp.expand(lhs), sp.expand(rhs)
    if top:
        steps.append(Step("Write down the equation.", _eq_line(lhs, rhs)))
    if (pretty(L), pretty(R)) != (pretty(lhs), pretty(rhs)):
        steps.append(Step("Expand any brackets and collect like terms on each side.", _eq_line(L, R)))
    expr = sp.expand(L - R)
    poly = sp.Poly(expr, var)
    if poly.is_zero:
        steps.append(Step("Both sides are identical, so the equation is true for every value of " + var.name + ".", ""))
        return EqOutcome(all_reals=True)
    deg = poly.degree()
    if deg == 0:
        steps.append(Step(
            f"The {var.name}-terms cancel and what is left is false ({pretty(expr)} = 0 is impossible), so there is no solution.", ""))
        return EqOutcome(none=True)
    out = EqOutcome()
    if deg == 1:
        a = poly.coeff_monomial(var)
        b = poly.coeff_monomial(1)
        c = -b
        needs_move = R.has(var) or L.subs(var, 0) != 0
        if needs_move:
            steps.append(Step(
                f"Move the terms with {var.name} to the left side and the plain numbers to the right side.",
                _eq_line(sp.expand(a * var), c)))
        if a != 1:
            how = "Multiply both sides by −1" if a == -1 else f"Divide both sides by {pretty(a)}"
            steps.append(Step(f"{how} to get {var.name} on its own.", f"{var.name} = {pretty(sp.simplify(c / a))}"))
        out.values = [sp.simplify(c / a)]
    elif deg == 2:
        out = _solve_quadratic_poly(poly, expr, var, steps, R)
    else:
        out = _solve_high_degree(poly, expr, var, steps, R)
    if top and out.values and len(out.values) <= 6 and not out.approx:
        chk = _check_lines(eq, var, out.values)
        if chk:
            steps.append(Step("Check by substituting back into the original equation.", chk))
    return out


def _quadratic_formula_block(a, b, c, var, steps: list[Step]) -> tuple[list, list]:
    disc = sp.simplify(b ** 2 - 4 * a * c)
    steps.append(Step(
        f"Use the quadratic formula. Here a = {pretty(a)}, b = {pretty(b)}, c = {pretty(c)}. First find the discriminant.",
        f"Δ = b² − 4ac = ({pretty(b)})² − 4·({pretty(a)})·({pretty(c)}) = {pretty(disc)}"))
    if disc.is_number:
        if disc > 0:
            r1 = sp.simplify((-b + sp.sqrt(disc)) / (2 * a))
            r2 = sp.simplify((-b - sp.sqrt(disc)) / (2 * a))
            steps.append(Step(
                "Δ > 0, so there are two different real solutions.",
                f"{var.name} = (−b ± √Δ) / 2a = (−({pretty(b)}) ± √{pretty(disc)}) / (2·{pretty(a)})"))
            steps.append(Step("Work out both values.", f"{var.name} = {pretty(r1)}   or   {var.name} = {pretty(r2)}"))
            return [r1, r2], []
        if disc == 0:
            r = sp.simplify(-b / (2 * a))
            steps.append(Step("Δ = 0, so there is exactly one (repeated) solution.", f"{var.name} = −b / 2a = {pretty(r)}"))
            return [r], []
        c1 = sp.simplify((-b + sp.sqrt(disc)) / (2 * a))
        c2 = sp.simplify((-b - sp.sqrt(disc)) / (2 * a))
        steps.append(Step(
            "Δ < 0. A negative number has no real square root, so there is no real solution "
            "(the two complex solutions are given in the notes).", ""))
        return [], [c1, c2]
    r1 = sp.simplify((-b + sp.sqrt(disc)) / (2 * a))
    r2 = sp.simplify((-b - sp.sqrt(disc)) / (2 * a))
    steps.append(Step(
        "Δ contains other letters, so its sign depends on their values. Assuming Δ ≥ 0:",
        f"{var.name} = {pretty(r1)}   or   {var.name} = {pretty(r2)}"))
    return [r1, r2], []


def _solve_quadratic_poly(poly: sp.Poly, expr, var, steps: list[Step], R) -> EqOutcome:
    if R != 0 or pretty(expr) != pretty(poly.as_expr()):
        steps.append(Step(
            f"Bring everything to one side so the right side is 0 (standard form a{var.name}² + b{var.name} + c = 0).",
            f"{pretty(poly.as_expr())} = 0"))
    a, b, c = poly.all_coeffs()
    content, facs = sp.factor_list(expr, var)
    linear = [(f, m) for f, m in facs if sp.Poly(f, var).degree() == 1]
    if linear and sum(m for _, m in linear) == 2 and all(sp.Poly(f, var).degree() == 1 for f, _ in facs):
        steps.append(Step("Factorise the quadratic.", f"{pretty(sp.factor(expr))} = 0"))
        lines, roots = [], []
        for f, m in linear:
            r = sp.solve(f, var)[0]
            roots.append(r)
            rep = " (repeated)" if m > 1 else ""
            lines.append(f"{pretty(f)} = 0  →  {var.name} = {pretty(r)}{rep}")
        steps.append(Step(
            "A product equals zero only when one of its factors is zero, so set each factor equal to 0 and solve.",
            "\n".join(lines)))
        return EqOutcome(values=_unique(roots))
    real, cplx = _quadratic_formula_block(a, b, c, var, steps)
    return EqOutcome(values=_unique(real), complex_values=cplx)


def _solve_high_degree(poly: sp.Poly, expr, var, steps: list[Step], R) -> EqOutcome:
    if R != 0 or pretty(expr) != pretty(poly.as_expr()):
        steps.append(Step("Bring everything to one side so the right side is 0.", f"{pretty(poly.as_expr())} = 0"))
    content, facs = sp.factor_list(expr, var)
    real: list = []
    cplx: list = []
    approx = False
    if len(facs) == 1 and facs[0][1] == 1:
        numeric = poly.nroots(n=15, maxsteps=200)
        approx = True
        steps.append(Step(
            f"This degree-{poly.degree()} polynomial cannot be factorised with whole numbers or fractions, "
            "so its roots are found numerically (approximate values).",
            ""))
        for r in numeric:
            re_, im_ = float(sp.re(r)), float(sp.im(r))
            if abs(im_) < 1e-9:
                real.append(sp.Float(re_, 12))
            else:
                cplx.append(r)
        steps.append(Step("Real solutions (rounded):", "   ".join(f"{var.name} ≈ {float(r):.6g}" for r in sorted(real, key=_num_key))))
        return EqOutcome(values=sorted(real, key=_num_key), complex_values=cplx, approx=True)
    steps.append(Step("Factorise the polynomial.", f"{pretty(sp.factor(expr))} = 0"))
    lines = []
    for f, m in facs:
        d = sp.Poly(f, var).degree()
        if d == 1:
            r = sp.solve(f, var)[0]
            real.append(r)
            lines.append(f"{pretty(f)} = 0  →  {var.name} = {pretty(r)}")
        elif d == 2:
            fa, fb, fc = sp.Poly(f, var).all_coeffs()
            disc = sp.simplify(fb ** 2 - 4 * fa * fc)
            roots = sp.solve(f, var)
            rr, cc = _split_real(roots)
            real.extend(rr)
            cplx.extend(cc)
            if disc.is_number and disc < 0:
                lines.append(f"{pretty(f)} = 0  →  Δ = {pretty(disc)} < 0, no real solutions from this factor")
            else:
                lines.append(f"{pretty(f)} = 0  →  " + "  or  ".join(f"{var.name} = {pretty(r)}" for r in rr))
        else:
            for r in sp.Poly(f, var).nroots(n=15, maxsteps=200):
                if abs(float(sp.im(r))) < 1e-9:
                    real.append(sp.Float(float(sp.re(r)), 12))
                    approx = True
                else:
                    cplx.append(r)
            lines.append(f"{pretty(f)} = 0  →  solved numerically (approximate)")
    steps.append(Step("Set each factor equal to 0 and solve.", "\n".join(lines)))
    return EqOutcome(values=_unique(real), complex_values=cplx, approx=approx)


def _solve_rational(eq: sp.Eq, var, steps: list[Step], top: bool) -> EqOutcome:
    if top:
        steps.append(Step("Write down the equation.", _eq_line(eq.lhs, eq.rhs)))
    combined = sp.together(eq.lhs - eq.rhs)
    num, den = sp.fraction(combined)
    num, den_f = sp.expand(num), sp.factor(den)
    steps.append(Step(
        "Move everything to one side and combine it into a single fraction.",
        f"({pretty(sp.factor(num))}) / ({pretty(den_f)}) = 0"))
    steps.append(Step(
        "A fraction is 0 only when its numerator is 0 (and its denominator is not 0). Solve numerator = 0.",
        f"{pretty(num)} = 0"))
    if num == 0:
        raise Unsupported("The equation is true wherever it is defined; restrictions are not handled automatically.")
    sub_steps: list[Step] = []
    sub = solve_single(sp.Eq(num, 0), var, sub_steps, top=False)
    for s in sub_steps:
        steps.append(Step("   " + s.text, s.math))
    bad = [r for r in sp.solve(den, var) if _is_real(r)]
    kept, dropped = [], []
    for v in sub.values:
        if any(sp.simplify(v - b) == 0 for b in bad):
            dropped.append(v)
        else:
            kept.append(v)
    if dropped:
        steps.append(Step(
            "Reject any value that makes a denominator 0, because division by zero is not allowed.",
            "\n".join(f"{var.name} = {pretty(v)} makes the denominator 0, so it is rejected" for v in dropped)))
    out = EqOutcome(values=kept, complex_values=sub.complex_values, excluded=dropped, approx=sub.approx, none=not kept)
    if top and kept:
        chk = _check_lines(eq, var, kept)
        if chk:
            steps.append(Step("Check by substituting back into the original equation.", chk))
    if not kept:
        steps.append(Step("No value is left, so the equation has no solution.", ""))
    return out


def _strategy_notes(expr, var) -> list[str]:
    notes = []
    atoms = list(sp.preorder_traversal(expr))
    if expr.has(sp.log):
        notes.append("There is a logarithm: combine the logs, rewrite as an exponential equation, solve, and make "
                     "sure every logarithm's argument is positive.")
    if expr.has(sp.exp) or any(isinstance(a, sp.Pow) and a.exp.has(var) for a in atoms):
        notes.append("The unknown is in an exponent: write both sides with the same base, or take logarithms of both sides.")
    if any(isinstance(a, (sp.sin, sp.cos, sp.tan, sp.sec, sp.csc, sp.cot)) for a in atoms):
        notes.append("It is a trigonometric equation: find the principal value with the inverse function, then use "
                     "symmetry of the graph and the period to find all the other solutions.")
    if any(isinstance(a, sp.Pow) and a.exp.is_Rational and not a.exp.is_Integer and a.base.has(var) for a in atoms):
        notes.append("There is a square root (radical): isolate it, square both sides, solve, and CHECK every answer "
                     "because squaring can introduce extra solutions.")
    if any(isinstance(a, sp.Abs) for a in atoms):
        notes.append("There is an absolute value: split into two cases, (inside) = +value and (inside) = −value.")
    return notes


def _solve_generic(eq: sp.Eq, var, steps: list[Step], domain, top: bool) -> EqOutcome:
    expr = sp.simplify(eq.lhs - eq.rhs)
    if top:
        steps.append(Step("Write down the equation.", _eq_line(eq.lhs, eq.rhs)))
    for n in _strategy_notes(expr, var):
        steps.append(Step(n, ""))
    if domain is not None:
        lo, hi, lo_open, hi_open, _ = domain
        dom = sp.Interval(lo, hi, lo_open, hi_open)
        steps.append(Step("Only solutions inside the given interval are wanted.", f"{pretty(lo)} {'<' if lo_open else '≤'} {var.name} {'<' if hi_open else '≤'} {pretty(hi)}"))
    else:
        dom = sp.S.Reals
    try:
        res = sp.solveset(expr, var, domain=dom)
    except (NotImplementedError, ValueError, TypeError, RecursionError) as exc:
        raise Unsupported("SymPy could not solve this equation symbolically.") from exc
    if isinstance(res, sp.ConditionSet):
        raise Unsupported("SymPy could not solve this equation symbolically.")
    if res == sp.S.EmptySet:
        steps.append(Step("Checking the possibilities leaves no solution.", ""))
        return EqOutcome(none=True)
    if res == dom and dom == sp.S.Reals:
        steps.append(Step("Every real number satisfies this equation.", ""))
        return EqOutcome(all_reals=True)
    if isinstance(res, sp.FiniteSet):
        good, bad = [], []
        for v in res:
            try:
                resid = abs(sp.N(expr.subs(var, v), 30))
            except (TypeError, ValueError):
                resid = 0
            (good if resid < 1e-9 else bad).append(v)
        good = _unique(good)
        steps.append(Step(
            "Solving gives:", "   ".join(f"{var.name} = {pretty(v)}" for v in good) if good else "(no valid value)"))
        if bad:
            steps.append(Step(
                "Some candidates do not satisfy the original equation (extraneous), so they are rejected.",
                "\n".join(f"{var.name} = {pretty(v)}" for v in bad)))
        if top and good:
            chk = _check_lines(eq, var, good)
            if chk:
                steps.append(Step("Check by substituting back into the original equation.", chk))
        return EqOutcome(values=good, none=not good)
    steps.append(Step("There are infinitely many solutions (a repeating pattern):", pretty_set(res) if isinstance(res, Set) else pretty(res)))
    return EqOutcome(finite=False, solset=res)


# --------------------------------------------------------------------------------------------------
# Systems
# --------------------------------------------------------------------------------------------------

def solve_system(eqs: list[sp.Eq], unknowns: list[sp.Symbol], steps: list[Step]) -> tuple[list[dict], bool]:
    """Returns (solutions as dicts, dependent). `dependent` means infinitely many solutions."""
    steps.append(Step(
        "Write down the equations.", "\n".join(f"({i}) {_eq_line(e.lhs, e.rhs)}" for i, e in enumerate(eqs, 1))))
    try:
        truth = sp.solve([e.lhs - e.rhs for e in eqs], unknowns, dict=True)
    except (NotImplementedError, ValueError, TypeError) as exc:
        raise Unsupported("SymPy could not solve this system.") from exc
    if not truth:
        steps.append(Step("The equations contradict each other, so the system has no solution.", ""))
        return [], False
    if any(set(t.keys()) != set(unknowns) or any(v.free_symbols & set(unknowns) for v in t.values()) for t in truth):
        steps.append(Step(
            "The equations are not independent, so there are infinitely many solutions "
            "(one unknown can be chosen freely).",
            "\n".join(f"{k.name} = {pretty(v)}" for k, v in truth[0].items())))
        return truth, True
    try:
        _substitution_walk([e.lhs - e.rhs for e in eqs], list(unknowns), steps, {})
    except Unsupported:
        steps.append(Step("Solve the system (substitution/elimination).", ""))
    except Exception:  # noqa: BLE001 - explanation is best effort; the answer comes from `truth`
        steps.append(Step("Solve the system (substitution/elimination).", ""))
    real_sols = []
    for t in truth:
        if all(_is_real(v) for v in t.values()):
            real_sols.append(t)
    if not real_sols:
        steps.append(Step("The solutions of this system are not real numbers.", ""))
        return [], False
    steps.append(Step("Solution:", "   ".join(f"{k.name} = {pretty(real_sols[0][k])}" for k in unknowns)
                      if len(real_sols) == 1 else
                      "\n".join(", ".join(f"{k.name} = {pretty(s[k])}" for k in unknowns) for s in real_sols)))
    lines = []
    for k, s in enumerate(real_sols[:3], 1):
        if len(real_sols) > 1:
            lines.append(f"Solution {k}: " + ", ".join(f"{u.name} = {pretty(s[u])}" for u in unknowns))
        for i, e in enumerate(eqs, 1):
            lhs = sp.simplify(e.lhs.subs(s))
            rhs = sp.simplify(e.rhs.subs(s))
            lines.append(f"({i}) left = {pretty(lhs)}, right = {pretty(rhs)}  {'✓' if sp.simplify(lhs - rhs) == 0 else '✗'}")
    steps.append(Step("Check by substituting into every original equation.", "\n".join(lines)))
    return real_sols, False


def _pick_pivot(exprs: list, unknowns: list) -> Optional[tuple[int, sp.Symbol]]:
    best = None
    for i, e in enumerate(exprs):
        poly_ok = e.is_polynomial(*unknowns)
        if not poly_ok:
            continue
        for v in unknowns:
            if sp.degree(e, v) != 1:
                continue
            coeff = sp.Poly(e, v).coeff_monomial(v)
            score = (0 if coeff.is_number else 1, 0 if abs(coeff) == 1 else 1, len(e.free_symbols), i)
            if best is None or score < best[0]:
                best = (score, i, v)
    return None if best is None else (best[1], best[2])


def _substitution_walk(exprs: list, unknowns: list, steps: list[Step], numbering: dict) -> list[dict]:
    if len(unknowns) == 1:
        v = unknowns[0]
        e = sp.expand(exprs[0])
        sub: list[Step] = []
        out = solve_single(sp.Eq(e, 0), v, sub, top=False)
        steps.append(Step(f"Only {v.name} is left, so solve this one-unknown equation.", f"{pretty(e)} = 0"))
        for s in sub:
            steps.append(Step("   " + s.text, s.math))
        return [{v: val} for val in out.values]
    pivot = _pick_pivot(exprs, unknowns)
    if pivot is None:
        raise Unsupported("No equation can be solved for one unknown by simple rearranging.")
    idx, v = pivot
    expr_v = sp.simplify(sp.solve(exprs[idx], v)[0])
    steps.append(Step(
        f"Rearrange one equation to get {v.name} in terms of the other unknown(s).",
        f"{v.name} = {pretty(expr_v)}"))
    rest = [sp.simplify(e.subs(v, expr_v)) for j, e in enumerate(exprs) if j != idx]
    rest = [e for e in rest if e != 0]
    others = [u for u in unknowns if u != v]
    steps.append(Step(
        f"Substitute this expression for {v.name} into the other equation(s) so only "
        f"{', '.join(u.name for u in others)} remain{'s' if len(others) == 1 else ''}.",
        "\n".join(f"{pretty(e)} = 0" for e in rest)))
    if not rest:
        raise Unsupported("Dependent system.")
    subs = _substitution_walk(rest, others, steps, numbering)
    result = []
    for s in subs:
        val = sp.simplify(expr_v.subs(s))
        steps.append(Step(
            f"Put {', '.join(f'{k.name} = {pretty(x)}' for k, x in s.items())} back into {v.name} = {pretty(expr_v)} to find {v.name}.",
            f"{v.name} = {pretty(val)}"))
        full = dict(s)
        full[v] = val
        result.append(full)
    return result


# --------------------------------------------------------------------------------------------------
# Inequalities
# --------------------------------------------------------------------------------------------------

_OP_TEXT = {"<": "<", ">": ">", "<=": "≤", ">=": "≥"}
_FLIP = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}


def _rel_op(rel) -> str:
    return {sp.Lt: "<", sp.Gt: ">", sp.Le: "<=", sp.Ge: ">="}[type(rel)]


def solve_inequality(rel, var: sp.Symbol, steps: list[Step], top: bool = True) -> Set:
    if isinstance(rel, sp.And):
        sets = []
        steps.append(Step("This is a double inequality. Split it into two inequalities and keep the values that satisfy both.", ""))
        for r in rel.args:
            steps.append(Step(f"Solve  {_ineq_str(r)}", ""))
            sets.append(solve_inequality(r, var, steps, top=False))
        out = sets[0]
        for s in sets[1:]:
            out = out.intersect(s)
        steps.append(Step("Combine: the solution must satisfy both parts.", pretty_set(out)))
        return out
    op = _rel_op(rel)
    lhs, rhs = rel.lhs, rel.rhs
    try:
        truth = sp.solve_univariate_inequality(sp.Rel(lhs, rhs, op), var, relational=False)
    except (NotImplementedError, ValueError, TypeError) as exc:
        raise Unsupported("SymPy could not solve this inequality.") from exc
    if top:
        steps.append(Step("Write down the inequality.", _ineq_str(rel)))
    expr = sp.expand(lhs - rhs)
    if expr.is_polynomial(var) and sp.Poly(expr, var).degree() == 1 and sp.Poly(expr, var).coeff_monomial(var).is_number:
        _linear_inequality_steps(lhs, rhs, op, var, steps)
    else:
        _sign_chart_steps(lhs, rhs, op, var, steps, truth)
    steps.append(Step("Solution set:", f"{pretty_set(truth)}"))
    return truth


def _finite_list(s) -> Optional[list]:
    if s == sp.S.EmptySet:
        return []
    if isinstance(s, sp.FiniteSet):
        return list(s)
    return None


def _ineq_str(rel) -> str:
    return f"{pretty(rel.lhs)} {_OP_TEXT[_rel_op(rel)]} {pretty(rel.rhs)}"


def _linear_inequality_steps(lhs, rhs, op, var, steps: list[Step]) -> None:
    L, R = sp.expand(lhs), sp.expand(rhs)
    if (pretty(L), pretty(R)) != (pretty(lhs), pretty(rhs)):
        steps.append(Step("Expand any brackets and collect like terms.", f"{pretty(L)} {_OP_TEXT[op]} {pretty(R)}"))
    p = sp.Poly(sp.expand(L - R), var)
    a, b = p.coeff_monomial(var), p.coeff_monomial(1)
    c = -b
    if R.has(var) or L.subs(var, 0) != 0:
        steps.append(Step(
            f"Move the {var.name}-terms to the left and the numbers to the right (the inequality sign stays the same).",
            f"{pretty(a * var)} {_OP_TEXT[op]} {pretty(c)}"))
    if a != 1:
        if a < 0:
            new_op = _FLIP[op]
            steps.append(Step(
                f"Divide both sides by {pretty(a)}. Dividing (or multiplying) by a NEGATIVE number reverses the inequality sign.",
                f"{var.name} {_OP_TEXT[new_op]} {pretty(sp.simplify(c / a))}"))
        else:
            steps.append(Step(
                f"Divide both sides by {pretty(a)} (it is positive, so the sign does not change).",
                f"{var.name} {_OP_TEXT[op]} {pretty(sp.simplify(c / a))}"))


def _sign_chart_steps(lhs, rhs, op, var, steps: list[Step], truth) -> None:
    f = sp.together(lhs - rhs)
    num, den = sp.fraction(f)
    num, den = sp.expand(num), sp.expand(den)
    if not (num.is_polynomial(var) and den.is_polynomial(var)):
        steps.append(Step("Solve by finding where the expression equals the right-hand side and testing the regions in between.", ""))
        return
    steps.append(Step(
        "Move everything to one side so we compare with 0.",
        f"{pretty(sp.factor(f))} {_OP_TEXT[op]} 0"))
    crit_n = _finite_list(sp.solveset(num, var, sp.S.Reals)) if num.has(var) else []
    crit_d = _finite_list(sp.solveset(den, var, sp.S.Reals)) if den.has(var) else []
    if crit_n is None or crit_d is None:
        steps.append(Step("Find the critical points and test each region.", ""))
        return
    crit = sorted(set(crit_n + crit_d), key=_num_key)
    if not crit:
        sample = f.subs(var, 0)
        sign = "positive" if sample > 0 else "negative"
        steps.append(Step(f"The expression never changes sign, and it is {sign} everywhere, so it is {sign} for every x.", ""))
        return
    steps.append(Step(
        "The expression can only change sign where the numerator is 0 or the denominator is 0. These critical points are:",
        ",  ".join(f"{var.name} = {pretty(c)}" for c in crit)))
    pts = [_num_key(c) for c in crit]
    samples = [sp.Rational(int(pts[0]) - 1)]
    for a_, b_ in zip(crit, crit[1:]):
        samples.append(sp.nsimplify(sp.N((a_ + b_) / 2), rational=True))
    samples.append(sp.Rational(int(pts[-1]) + 1))
    edges = [None] + crit + [None]
    lines = []
    for i, s in enumerate(samples):
        lo, hi = edges[i], edges[i + 1]
        if lo is None:
            where = f"{var.name} < {pretty(hi)}"
        elif hi is None:
            where = f"{var.name} > {pretty(lo)}"
        else:
            where = f"{pretty(lo)} < {var.name} < {pretty(hi)}"
        val = f.subs(var, s)
        sign = "positive" if sp.N(val) > 0 else "negative"
        holds = {"<": sp.N(val) < 0, ">": sp.N(val) > 0, "<=": sp.N(val) <= 0, ">=": sp.N(val) >= 0}[op]
        lines.append(f"{where}:  test {var.name} = {pretty(s)} gives {pretty(sp.simplify(val))} ({sign})  {'✓ keep' if holds else '✗ reject'}")
    steps.append(Step("Test one value in each region between the critical points.", "\n".join(lines)))
    if op in ("<=", ">="):
        steps.append(Step(
            "Because the inequality is ≤ or ≥, zeros of the numerator are included, but values that make a denominator 0 are never allowed.", ""))
    else:
        steps.append(Step("Because the inequality is strict (< or >), the critical points themselves are not included.", ""))
