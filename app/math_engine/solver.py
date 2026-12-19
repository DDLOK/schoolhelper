"""Solve a problem given as text: returns a readable Solution plus a Reference for the answer checker."""

from __future__ import annotations

import hashlib
import re
from typing import Optional

import sympy as sp

from app.math_engine import calculus, exprtasks
from app.math_engine import parser as P
from app.math_engine.algebra import EqOutcome, Unsupported, solve_inequality, solve_single, solve_system
from app.math_engine.fmt import canon, pretty, pretty_set
from app.math_engine.models import (
    STATUS_ERROR,
    STATUS_OK,
    STATUS_UNPARSED,
    STATUS_UNSUPPORTED,
    Reference,
    Solution,
    Step,
)

UNPARSED_PREFIX = "I couldn't turn this problem into SymPy, so I won't guess an answer. "


def problem_key(text: str) -> str:
    norm = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def solve_problem(text: str) -> tuple[Solution, Optional[Reference]]:
    try:
        parsed = P.parse_problem(text)
    except P.ParseError as exc:
        return Solution(status=STATUS_UNPARSED, message=UNPARSED_PREFIX + f"Reason: {exc}"), None
    except Exception as exc:  # noqa: BLE001
        return Solution(status=STATUS_UNPARSED, message=UNPARSED_PREFIX + f"Reason: {type(exc).__name__}: {exc}"), None
    try:
        return _dispatch(parsed)
    except Unsupported as exc:
        return Solution(status=STATUS_UNSUPPORTED, kind=parsed.kind, understood_as=parsed.echo,
                        message=f"I understood the problem, but I can't solve this type step by step: {exc}"), None
    except P.ParseError as exc:
        return Solution(status=STATUS_UNPARSED, kind=parsed.kind, understood_as=parsed.echo,
                        message=UNPARSED_PREFIX + f"Reason: {exc}"), None
    except RecursionError:
        return Solution(status=STATUS_ERROR, kind=parsed.kind, understood_as=parsed.echo,
                        message="The expression is too complicated for me to solve."), None
    except Exception as exc:  # noqa: BLE001 - the GUI must never crash on a maths bug
        return Solution(status=STATUS_ERROR, kind=parsed.kind, understood_as=parsed.echo,
                        message=f"Unexpected error while solving ({type(exc).__name__}: {exc})."), None


def _dispatch(p: P.ParsedProblem) -> tuple[Solution, Reference]:
    handler = {
        P.KIND_SOLVE: _do_solve,
        P.KIND_INEQUALITY: _do_inequality,
        P.KIND_EXPAND: _do_expand,
        P.KIND_FACTOR: _do_factor,
        P.KIND_SIMPLIFY: _do_simplify,
        P.KIND_EVALUATE: _do_evaluate,
        P.KIND_DIFF: _do_diff,
        P.KIND_INTEGRAL: _do_integral,
        P.KIND_LIMIT: _do_limit,
    }[p.kind]
    return handler(p)


def _base(p: P.ParsedProblem) -> Solution:
    return Solution(status=STATUS_OK, kind=p.kind, understood_as=p.echo)


def _to_degrees(v):
    return sp.simplify(v * 180 / sp.pi)


def _fmt_values(var, values, degrees: bool, approx: bool) -> str:
    parts = []
    for v in values:
        if approx or isinstance(v, sp.Float):
            parts.append(f"{var.name} ≈ {float(v):.6g}")
        elif degrees:
            parts.append(f"{var.name} = {pretty(_to_degrees(v))}°  ({pretty(v)} rad)")
        else:
            parts.append(f"{var.name} = {pretty(v)}")
    return "   or   ".join(parts)


def _do_solve(p: P.ParsedProblem) -> tuple[Solution, Reference]:
    sol = _base(p)
    if len(p.equations) > 1:
        return _do_system(p, sol)
    eq = p.equations[0]
    var = p.var
    if len(p.unknowns) == 1 and len(set(sp.Eq(eq.lhs, eq.rhs).free_symbols)) > 1:
        sol.notes.append(f"Other letters are treated as constants; solving for {var.name}.")
    others = [s for s in (eq.lhs - eq.rhs).free_symbols if s != var]
    if others:
        sol.notes.append(f"Solving for {var.name}; {', '.join(sorted(o.name for o in others))} are treated as constants.")
    out: EqOutcome = solve_single(eq, var, sol.steps, domain=p.domain)
    ref = Reference(kind=p.kind, answer_type="values", problem=p, unknowns=[var], var=var, equation=eq, degrees=p.degrees)
    if out.all_reals:
        sol.final, sol.canon = "Every real number is a solution (the equation is an identity).", "all real numbers"
        ref.all_reals = True
    elif out.none:
        sol.final, sol.canon = "No real solution.", "no solution"
        ref.no_solution = True
    elif not out.finite:
        sol.final = f"{var.name} ∈ {pretty_set(out.solset)}"
        sol.canon = sp.sstr(out.solset)
        ref.finite, ref.solset = False, out.solset
        sol.notes.append("This equation has infinitely many solutions (a repeating pattern), so I can check "
                         "whether a value you give is a solution but not whether you found all of them.")
    else:
        ref.values = out.values
        ref.approx = out.approx
        sol.final = _fmt_values(var, out.values, p.degrees and p.domain is not None, out.approx)
        sol.canon = ", ".join(canon(v) for v in out.values)
        if out.approx:
            sol.notes.append("These solutions are numerical approximations (the exact roots are not simple expressions).")
    if out.complex_values:
        sol.notes.append("There are also complex (non-real) solutions: " + ", ".join(
            f"{var.name} = {pretty(sp.N(c, 6) if c.has(sp.Float) else c)}" for c in out.complex_values[:4]))
    if out.excluded:
        sol.notes.append("Excluded because they make a denominator zero: " + ", ".join(f"{var.name} = {pretty(c)}" for c in out.excluded))
    if p.degrees and p.domain is None:
        sol.notes.append("The problem mentions degrees; values are shown in the units the equation used.")
    return sol, ref


def _do_system(p: P.ParsedProblem, sol: Solution) -> tuple[Solution, Reference]:
    sols, dependent = solve_system(p.equations, p.unknowns, sol.steps)
    ref = Reference(kind=p.kind, answer_type="tuples", problem=p, unknowns=p.unknowns, equation=p.equations)
    if dependent:
        ref.answer_type = "none"
        sol.final = "Infinitely many solutions."
        sol.canon = "infinitely many"
        ref.all_reals = True
    elif not sols:
        sol.final, sol.canon = "No solution.", "no solution"
        ref.no_solution = True
    else:
        ref.tuples = sols
        sol.final = "   or   ".join(", ".join(f"{k.name} = {pretty(s[k])}" for k in p.unknowns) for s in sols)
        sol.canon = "; ".join(", ".join(f"{k.name}={canon(s[k])}" for k in p.unknowns) for s in sols)
    return sol, ref


def _do_inequality(p: P.ParsedProblem) -> tuple[Solution, Reference]:
    sol = _base(p)
    result = solve_inequality(p.relation, p.var, sol.steps)
    ref = Reference(kind=p.kind, answer_type="set", problem=p, var=p.var, solset=result, unknowns=[p.var])
    if result == sp.S.EmptySet:
        sol.final, sol.canon = "No real solution.", "no solution"
        ref.no_solution = True
    elif result == sp.S.Reals:
        sol.final, sol.canon = "Every real number is a solution.", "all real numbers"
        ref.all_reals = True
    else:
        sol.final = f"{p.var.name} ∈ {pretty_set(result)}   ({_set_as_inequalities(result, p.var)})"
        sol.canon = sp.sstr(result)
    return sol, ref


def _set_as_inequalities(s, var) -> str:
    """(-oo, -2) U [1, oo)  ->  x < -2 or x ≥ 1"""
    v = var.name

    def one(iv) -> str:
        if isinstance(iv, sp.FiniteSet):
            return " or ".join(f"{v} = {pretty(a)}" for a in iv.args)
        if isinstance(iv, sp.Interval):
            lo_inf, hi_inf = iv.start == -sp.oo, iv.end == sp.oo
            lo_op = "<" if iv.left_open else "≤"
            hi_op = "<" if iv.right_open else "≤"
            if lo_inf and hi_inf:
                return "all real numbers"
            if lo_inf:
                return f"{v} {hi_op} {pretty(iv.end)}"
            if hi_inf:
                return f"{v} {'>' if iv.left_open else '≥'} {pretty(iv.start)}"
            return f"{pretty(iv.start)} {lo_op} {v} {hi_op} {pretty(iv.end)}"
        return pretty_set(iv)

    if isinstance(s, sp.Union):
        parts = sorted(s.args, key=lambda a: float(sp.N(a.start)) if isinstance(a, sp.Interval) and a.start.is_finite else (-1e300 if isinstance(a, sp.Interval) else float(sp.N(a.args[0])) if a.args else 0))
        return " or ".join(one(a) for a in parts)
    return one(s)


def _expr_ref(p: P.ParsedProblem, result) -> Reference:
    return Reference(kind=p.kind, answer_type="expr", problem=p, expr=result, var=p.var, unknowns=list(p.unknowns))


def _do_expand(p):
    sol = _base(p)
    res = exprtasks.expand_steps(p.expr, sol.steps)
    sol.final, sol.canon = pretty(res), canon(res)
    return sol, _expr_ref(p, res)


def _do_factor(p):
    sol = _base(p)
    res = exprtasks.factor_steps(p.expr, p.var, sol.steps)
    sol.final, sol.canon = pretty(res), canon(res)
    return sol, _expr_ref(p, res)


def _do_simplify(p):
    sol = _base(p)
    res = exprtasks.simplify_steps(p.expr, p.var, sol.steps)
    sol.final, sol.canon = pretty(res), canon(res)
    return sol, _expr_ref(p, res)


def _do_evaluate(p):
    sol = _base(p)
    try:
        res = exprtasks.arithmetic_steps(p.fragment or pretty(p.expr), sol.steps)
    except (Unsupported, P.ParseError):
        sol.steps.clear()
        res = sp.simplify(p.expr)
        sol.steps.append(Step("Evaluate the expression.", f"{pretty(p.expr)} = {pretty(res)}"))
    exact = sp.nsimplify(res) if isinstance(res, sp.Float) else res
    sol.final = pretty(exact)
    sol.canon = canon(exact)
    if not exact.is_Integer and exact.is_number:
        dec = sp.N(exact, 10)
        sol.final += f"   ≈ {float(dec):.8g}"
    return sol, _expr_ref(p, exact)


def _do_diff(p):
    sol = _base(p)
    res = calculus.derivative_steps(p.expr, p.var, p.order, sol.steps)
    if p.point is not None:
        val = sp.simplify(res.subs(p.var, p.point))
        sol.steps.append(Step(f"Substitute {p.var.name} = {pretty(p.point)}.", f"{pretty(res.subs(p.var, p.point))} = {pretty(val)}"))
        sol.final, sol.canon = pretty(val), canon(val)
        ref = Reference(kind=p.kind, answer_type="expr", problem=p, expr=val, var=p.var)
        return sol, ref
    sol.final = pretty(res)
    sol.canon = canon(res)
    return sol, _expr_ref(p, res)


def _do_integral(p):
    sol = _base(p)
    if p.lower is None:
        F = calculus.antiderivative_steps(p.expr, p.var, sol.steps)
        sol.final = f"{pretty(F)} + C"
        sol.canon = canon(F)
        ref = Reference(kind=p.kind, answer_type="antiderivative", problem=p, expr=F, var=p.var)
        ref.equation = p.expr
        return sol, ref
    res = calculus.definite_integral_steps(p.expr, p.var, p.lower, p.upper, sol.steps)
    sol.final = pretty(res)
    if not res.is_Integer and res.is_number:
        sol.final += f"   ≈ {float(sp.N(res, 10)):.8g}"
    sol.canon = canon(res)
    return sol, _expr_ref(p, res)


def _do_limit(p):
    sol = _base(p)
    val, dne = calculus.limit_steps(p.expr, p.var, p.point, p.direction, sol.steps)
    ref = Reference(kind=p.kind, answer_type="expr", problem=p, expr=val, var=p.var, dne=dne)
    if dne:
        sol.final, sol.canon = "The limit does not exist.", "does not exist"
    else:
        sol.final, sol.canon = pretty(val), canon(val)
        if val.is_number and val.is_finite and not val.is_Integer:
            sol.final += f"   ≈ {float(sp.N(val, 10)):.8g}"
    return sol, ref
