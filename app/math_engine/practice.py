"""Practice mode: generate similar problems with different numbers.

A problem is parsed, its numbers are changed, and the new problem is only kept if the solver can solve it
and the answer is 'nice' (rational / simple), so the student is not handed an unsolvable monster.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from typing import Optional

import sympy as sp

from app.math_engine import parser as P
from app.math_engine.fmt import pretty
from app.math_engine.solver import solve_problem


@dataclass
class PracticeProblem:
    text: str
    kind: str
    answer: str = ""          # human-readable final answer (for the 'reveal' button)


class PracticeUnavailable(Exception):
    pass


def _src(e) -> str:
    s = sp.sstr(e).replace("**", "^")
    s = re.sub(r"\blog\(", "ln(", s)
    s = re.sub(r"(?<![\w^.])(\d+)\*(?=[A-Za-z(])", r"\1", s)      # 4*x -> 4x
    s = re.sub(r"(?<=[\w)])\*(?=\()", "", s)                       # x*(x+1) -> x(x+1)
    s = re.sub(r"\)\*(?=[A-Za-z])", ")", s)                         # (x+1)*x -> (x+1)x
    return s


def _perturb(e, rnd: random.Random, rate: float = 0.85):
    if e.is_Integer:
        if abs(e) > 1000 or rnd.random() > rate:
            return e
        step = max(1, int(abs(e) * 0.6))
        delta = rnd.choice([d for d in range(-max(3, step), max(3, step) + 1) if d != 0])
        new = e + delta
        if new == 0 or (new > 0) != (e > 0):
            new = e + abs(delta) * (1 if e > 0 else -1)
        return sp.Integer(new)
    if e.is_Rational and not e.is_Integer:
        sign = 1 if e > 0 else -1
        return sp.Rational(sign * rnd.randint(1, 3), rnd.choice([2, 3, 4, 5]))
    if e.is_Pow:
        base, ex = e.as_base_exp()
        if ex.is_Integer and ex >= 3 and base.is_Symbol and rnd.random() < 0.35:
            ex = ex + rnd.choice([-1, 1])                 # x^3 -> x^2 or x^4 (still the same kind of problem)
        return sp.Pow(_perturb(base, rnd, rate), ex)
    if e.is_Atom:
        return e
    return e.func(*[_perturb(a, rnd, rate) for a in e.args])


def _nice(v, allow_irrational: bool) -> bool:
    if not v.is_number:
        return True
    if v.is_Rational:
        return abs(v.q) <= 12 and abs(v.p) <= 400
    return allow_irrational and sp.count_ops(v) <= 8


def _render(p: P.ParsedProblem, expr=None, eqs=None, rel=None, lower=None, upper=None, point=None) -> str:
    k = p.kind
    if k == P.KIND_SOLVE:
        return "Solve " + " and ".join(f"{_src(e.lhs)} = {_src(e.rhs)}" for e in eqs)
    if k == P.KIND_INEQUALITY:
        op = {sp.Lt: "<", sp.Gt: ">", sp.Le: "<=", sp.Ge: ">="}[type(rel)]
        return f"Solve {_src(rel.lhs)} {op} {_src(rel.rhs)}"
    if k == P.KIND_EXPAND:
        return f"Expand {_src(expr)}"
    if k == P.KIND_FACTOR:
        return f"Factorise {_src(expr)}"
    if k == P.KIND_SIMPLIFY:
        return f"Simplify {_src(expr)}"
    if k == P.KIND_EVALUATE:
        return f"Evaluate {_src(expr)}"
    if k == P.KIND_DIFF:
        v = p.var.name
        if p.point is not None:
            return f"Find the derivative of {_src(expr)} with respect to {v} at {v} = {_src(point)}"
        if p.order > 1:
            return f"Find the {'second' if p.order == 2 else 'third'} derivative of {_src(expr)} with respect to {v}"
        return f"Differentiate {_src(expr)} with respect to {v}"
    if k == P.KIND_INTEGRAL:
        v = p.var.name
        if lower is None:
            return f"Integrate {_src(expr)} d{v}"
        return f"Evaluate the integral of {_src(expr)} d{v} from {_src(lower)} to {_src(upper)}"
    if k == P.KIND_LIMIT:
        v = p.var.name
        return f"Find the limit of {_src(expr)} as {v} approaches {_src(point)}{p.direction}"
    raise PracticeUnavailable("This type of problem has no practice generator yet.")


def _quadratic_from_roots(p: P.ParsedProblem, rnd: random.Random):
    """x² + bx + c (or a·…) with whole-number roots, in the problem's own variable."""
    x = p.var
    r1, r2 = rnd.randint(-9, 9), rnd.randint(-9, 9)
    a = rnd.choice([1, 1, 1, 2, 3])
    return sp.expand(a * (x - r1) * (x - r2))


def _is_simple_quadratic(p: P.ParsedProblem) -> bool:
    if p.kind == P.KIND_SOLVE and len(p.equations) == 1 and p.domain is None:
        e = sp.expand(p.equations[0].lhs - p.equations[0].rhs)
        return e.is_polynomial(p.var) and sp.Poly(e, p.var).degree() == 2 and len(e.free_symbols) == 1
    if p.kind == P.KIND_FACTOR and p.var is not None and p.expr.is_polynomial(p.var):
        return sp.Poly(sp.expand(p.expr), p.var).degree() == 2 and len(p.expr.free_symbols) == 1
    return False


def generate(problem_text: str, count: int = 3, seed: Optional[int] = None, max_attempts: int = 400) -> list[PracticeProblem]:
    rnd = random.Random(seed)
    try:
        p = P.parse_problem(problem_text)
    except P.ParseError as exc:
        raise PracticeUnavailable(f"I can't read the original problem, so I can't make similar ones: {exc}") from exc
    if p.kind == P.KIND_SOLVE and p.domain is not None:
        raise PracticeUnavailable("Practice problems for trigonometric equations with an interval are not available yet.")
    if p.kind == P.KIND_LIMIT and p.point in (sp.oo, -sp.oo):
        pass
    seen = {re.sub(r"\s+", "", problem_text.lower())}
    out: list[PracticeProblem] = []
    attempts = 0
    allow_irrational = p.kind in (P.KIND_DIFF, P.KIND_INTEGRAL, P.KIND_EXPAND, P.KIND_SIMPLIFY, P.KIND_EVALUATE)
    while len(out) < count and attempts < max_attempts:
        attempts += 1
        try:
            text = _make_text(p, rnd)
        except PracticeUnavailable:
            raise
        except Exception:  # noqa: BLE001
            continue
        key = re.sub(r"\s+", "", text.lower())
        if key in seen or len(text) > 160:
            continue
        sol, ref = solve_problem(text)
        if not sol.ok or ref is None:
            continue
        if not _answer_is_nice(ref, allow_irrational):
            continue
        seen.add(key)
        out.append(PracticeProblem(text=text, kind=p.kind, answer=sol.final))
    if not out:
        raise PracticeUnavailable("I could not make a clean similar problem from this one; try another problem.")
    return out


def _perturb_numbers_in_text(fragment: str, rnd: random.Random) -> str:
    """Change the plain numbers of an arithmetic expression, leaving exponents alone."""
    def repl(m):
        n = int(m.group(0))
        if n == 0 or rnd.random() > 0.8:
            return m.group(0)
        return str(max(1, n + rnd.choice([-3, -2, -1, 1, 2, 3, 4])))
    return re.sub(r"(?<![\^\d.])\d+(?![\d.])(?!\s*\^)", repl, fragment).replace(" ", " ")


def _cancelling_rational(p: P.ParsedProblem) -> bool:
    if p.var is None or p.expr is None or len(p.expr.free_symbols) != 1:
        return False
    t = sp.together(p.expr)
    return sp.cancel(t) != t and sp.fraction(t)[1].has(p.var)


def _build_cancelling(var, rnd: random.Random):
    a = rnd.choice([i for i in range(-6, 7) if i != 0])
    b = rnd.choice([i for i in range(-6, 7) if i not in (0, a)])
    k = rnd.choice([1, 1, 2, 3])
    num = sp.expand(k * (var - a) * (var + b))
    return f"({_src(num)})/({_src(var - a)})", a


def _make_text(p: P.ParsedProblem, rnd: random.Random) -> str:
    k = p.kind
    if k == P.KIND_EVALUATE and p.fragment:
        text = _perturb_numbers_in_text(p.fragment, rnd)
        return "Evaluate " + text
    if k == P.KIND_SIMPLIFY and _cancelling_rational(p):
        frag, _ = _build_cancelling(p.var, rnd)
        return "Simplify " + frag
    if k == P.KIND_LIMIT and p.point is not None and p.point.is_finite and _cancelling_rational(p):
        frag, a = _build_cancelling(p.var, rnd)
        return f"Find the limit of {frag} as {p.var.name} approaches {a}"
    if _is_simple_quadratic(p):
        x = p.var
        q = _quadratic_from_roots(p, rnd)
        if k == P.KIND_FACTOR:
            return _render(p, expr=q)
        # keep the original shape: ax² + bx + c = rhs  ->  same but rebuilt
        eq0 = p.equations[0]
        if eq0.rhs != 0 and rnd.random() < 0.5:
            move = rnd.randint(-5, 5)
            return _render(p, eqs=[sp.Eq(q + move * x, move * x)])
        return _render(p, eqs=[sp.Eq(q, 0)])
    if k == P.KIND_SOLVE:
        eqs = [sp.Eq(_perturb(e.lhs, rnd), _perturb(e.rhs, rnd)) for e in p.equations]
        return _render(p, eqs=eqs)
    if k == P.KIND_INEQUALITY:
        rel = p.relation
        if isinstance(rel, sp.And):
            raise PracticeUnavailable("Practice problems for double inequalities are not available yet.")
        new = type(rel)(_perturb(rel.lhs, rnd), _perturb(rel.rhs, rnd))
        if not isinstance(new, (sp.Lt, sp.Gt, sp.Le, sp.Ge)):
            raise ValueError("degenerate")
        return _render(p, rel=new)
    if k in (P.KIND_EXPAND, P.KIND_FACTOR, P.KIND_SIMPLIFY, P.KIND_EVALUATE, P.KIND_DIFF):
        expr = _perturb(p.expr, rnd)
        if k == P.KIND_DIFF and expr == p.expr:
            expr = expr * rnd.randint(2, 6)
        return _render(p, expr=expr, point=None if p.point is None else _perturb(p.point, rnd, 0.5))
    if k == P.KIND_INTEGRAL:
        lo = p.lower
        hi = p.upper
        if lo is not None:
            lo = sp.Integer(rnd.randint(0, 2))
            hi = lo + rnd.randint(1, 3)
        expr = _perturb(p.expr, rnd)
        if expr == p.expr:
            expr = expr * rnd.randint(2, 6)
        return _render(p, expr=expr, lower=lo, upper=hi)
    if k == P.KIND_LIMIT:
        return _render(p, expr=_perturb(p.expr, rnd), point=p.point)
    raise PracticeUnavailable("No practice generator for this type of problem yet.")


def _answer_is_nice(ref, allow_irrational: bool) -> bool:
    if ref.answer_type == "values":
        if ref.all_reals or ref.no_solution:
            return False       # boring: practise problems that have a real answer
        return bool(ref.values) and all(_nice(v, False) for v in ref.values) and not ref.approx
    if ref.answer_type == "tuples":
        return bool(ref.tuples) and all(_nice(v, False) for t in ref.tuples for v in t.values())
    if ref.answer_type == "set":
        if ref.solset in (sp.S.Reals, sp.S.EmptySet):
            return False
        ends = []
        for part in (ref.solset.args if isinstance(ref.solset, sp.Union) else [ref.solset]):
            if isinstance(part, sp.Interval):
                ends += [b for b in (part.start, part.end) if b not in (sp.oo, -sp.oo)]
            elif isinstance(part, sp.FiniteSet):
                ends += list(part.args)
        return all(_nice(e, False) for e in ends)
    if ref.answer_type == "expr":
        if ref.dne:
            return False
        e = ref.expr
        if e.is_number:
            return _nice(e, allow_irrational)
        return sp.count_ops(e) <= 30
    if ref.answer_type == "antiderivative":
        return sp.count_ops(ref.expr) <= 30
    return False
