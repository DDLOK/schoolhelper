"""Derivatives, integrals and limits with plain-English steps.

Derivative steps follow the expression tree (sum, constant multiple, product, quotient, power, chain rule).
Integral steps come from SymPy's manualintegrate rule tree. Every final answer is cross-checked.
"""

from __future__ import annotations

import sympy as sp
from sympy.integrals import manualintegrate as mi

from app.math_engine.algebra import Unsupported
from app.math_engine.fmt import pretty
from app.math_engine.models import Step

# --------------------------------------------------------------------------------------------------
# Derivatives
# --------------------------------------------------------------------------------------------------

_DERIV_TABLE = {
    sp.sin: lambda u: sp.cos(u),
    sp.cos: lambda u: -sp.sin(u),
    sp.tan: lambda u: sp.sec(u) ** 2,
    sp.cot: lambda u: -sp.csc(u) ** 2,
    sp.sec: lambda u: sp.sec(u) * sp.tan(u),
    sp.csc: lambda u: -sp.csc(u) * sp.cot(u),
    sp.asin: lambda u: 1 / sp.sqrt(1 - u ** 2),
    sp.acos: lambda u: -1 / sp.sqrt(1 - u ** 2),
    sp.atan: lambda u: 1 / (1 + u ** 2),
    sp.sinh: lambda u: sp.cosh(u),
    sp.cosh: lambda u: sp.sinh(u),
    sp.tanh: lambda u: 1 / sp.cosh(u) ** 2,
    sp.log: lambda u: 1 / u,
    sp.exp: lambda u: sp.exp(u),
}


class _Diff:
    def __init__(self, x: sp.Symbol, steps: list[Step]):
        self.x = x
        self.steps = steps
        self.budget = 60

    def d(self, e, depth: int = 0):
        x = self.x
        pad = "   " * min(depth, 3)
        self.budget -= 1
        if self.budget < 0:
            raise Unsupported("The expression is too long to differentiate step by step.")
        if not e.has(x):
            return sp.Integer(0)
        if e == x:
            return sp.Integer(1)
        if e.is_Add:
            self.steps.append(Step(f"{pad}Sum rule: differentiate each term separately and add the results.", ""))
            parts = []
            for t in e.args:
                if not t.has(x):
                    self.steps.append(Step(f"{pad}The derivative of the constant {pretty(t)} is 0.", f"{pad}d/d{x.name}[{pretty(t)}] = 0"))
                    continue
                r = self.d(t, depth + 1)
                self.steps.append(Step("", f"{pad}d/d{x.name}[{pretty(t)}] = {pretty(r)}"))
                parts.append(r)
            return sp.Add(*parts)
        if e.is_Mul:
            const, rest = e.as_independent(x, as_Add=False)
            if const != 1:
                self.steps.append(Step(
                    f"{pad}Constant multiple rule: the constant {pretty(const)} stays in front while we differentiate the rest.", ""))
                r = self.d(rest, depth + 1)
                return const * r
            num, den = sp.fraction(e)
            if den.has(x) and num.has(x) and den.func != sp.exp and num.func != sp.exp:
                self.steps.append(Step(
                    f"{pad}Quotient rule: d(u/v) = (u′v − uv′) / v²,  with u = {pretty(num)} and v = {pretty(den)}.", ""))
                du = self.d(num, depth + 1)
                self.steps.append(Step("", f"{pad}u′ = {pretty(du)}"))
                dv = self.d(den, depth + 1)
                self.steps.append(Step("", f"{pad}v′ = {pretty(dv)}"))
                res = (du * den - num * dv) / den ** 2
                self.steps.append(Step(f"{pad}Put u, v, u′ and v′ into the quotient rule.", f"{pad}{pretty(res)}"))
                return res
            factors = sp.Mul.make_args(e)
            u, v = factors[0], sp.Mul(*factors[1:])
            self.steps.append(Step(
                f"{pad}Product rule: d(uv) = u′v + uv′,  with u = {pretty(u)} and v = {pretty(v)}.", ""))
            du = self.d(u, depth + 1)
            self.steps.append(Step("", f"{pad}u′ = {pretty(du)}"))
            dv = self.d(v, depth + 1)
            self.steps.append(Step("", f"{pad}v′ = {pretty(dv)}"))
            res = du * v + u * dv
            self.steps.append(Step(f"{pad}Put them together: u′v + uv′.", f"{pad}{pretty(res)}"))
            return res
        if e.is_Pow:
            base, ex = e.as_base_exp()
            if not ex.has(x):
                if base == x:
                    res = ex * x ** (ex - 1)
                    self.steps.append(Step(f"{pad}Power rule: d/d{x.name}[{x.name}^n] = n·{x.name}^(n−1), here n = {pretty(ex)}.", f"{pad}{pretty(res)}"))
                    return res
                self.steps.append(Step(
                    f"{pad}Chain rule with a power: d/d{x.name}[u^n] = n·u^(n−1)·u′,  with u = {pretty(base)} and n = {pretty(ex)}.", ""))
                du = self.d(base, depth + 1)
                self.steps.append(Step("", f"{pad}u′ = {pretty(du)}"))
                return ex * base ** (ex - 1) * du
            if not base.has(x):
                if base == sp.E:
                    self.steps.append(Step(f"{pad}Exponential rule: d/d{x.name}[e^u] = e^u·u′,  with u = {pretty(ex)}.", ""))
                    du = self.d(ex, depth + 1)
                    return e * du
                self.steps.append(Step(
                    f"{pad}Exponential rule: d/d{x.name}[a^u] = a^u·ln(a)·u′,  with a = {pretty(base)} and u = {pretty(ex)}.", ""))
                du = self.d(ex, depth + 1)
                return e * sp.log(base) * du
            self.steps.append(Step(
                f"{pad}The unknown is in both the base and the exponent, so use logarithmic differentiation: "
                "d/dx[f^g] = f^g·(g′·ln f + g·f′/f).", ""))
            dg = self.d(ex, depth + 1)
            df = self.d(base, depth + 1)
            return e * (dg * sp.log(base) + ex * df / base)
        if len(e.args) == 1 and type(e) in _DERIV_TABLE:
            u = e.args[0]
            outer = _DERIV_TABLE[type(e)](u)
            name = {sp.log: "ln"}.get(type(e), type(e).__name__)
            if u == x:
                self.steps.append(Step(f"{pad}Standard derivative: d/d{x.name}[{name}({x.name})] = {pretty(outer)}.", ""))
                return outer
            self.steps.append(Step(
                f"{pad}Chain rule: differentiate the outer function {name}(u) to get {pretty(_DERIV_TABLE[type(e)](sp.Symbol('u')))}, "
                f"then multiply by u′, with u = {pretty(u)}.", ""))
            du = self.d(u, depth + 1)
            self.steps.append(Step("", f"{pad}u′ = {pretty(du)}"))
            return outer * du
        self.steps.append(Step(f"{pad}Differentiate {pretty(e)} using the standard rules.", ""))
        return sp.diff(e, x)


def derivative_steps(expr, x: sp.Symbol, order: int, steps: list[Step]):
    """Returns the simplified derivative of the given order."""
    current = expr
    for k in range(1, order + 1):
        label = "" if order == 1 else f"({'first' if k == 1 else 'second' if k == 2 else 'third'} derivative) "
        steps.append(Step(f"{label}Differentiate with respect to {x.name}.", f"d/d{x.name}[{pretty(current)}]"))
        raw = _Diff(x, steps).d(current)
        truth = sp.diff(current, x)
        if sp.simplify(raw - truth) != 0 and not _numeric_equal(raw, truth, x):
            raw = truth
        final = best_form(truth)
        if pretty(raw) != pretty(final):
            last_math = steps[-1].math.strip() if steps else ""
            if last_math != pretty(raw):
                steps.append(Step("Put the pieces together.", pretty(raw)))
            steps.append(Step("Simplify.", pretty(final)))
        else:
            steps.append(Step("Result.", pretty(final)))
        current = final
    return current


def best_form(e):
    """The shortest of a few equivalent forms (simplified / factored / combined)."""
    def numden(v):
        n, d = sp.fraction(sp.together(v))
        return sp.simplify(n) / sp.factor(d)

    cands = []
    for fn in (sp.simplify, sp.factor, lambda v: sp.together(sp.simplify(v)), numden):
        try:
            cands.append(fn(e))
        except Exception:  # noqa: BLE001
            continue
    return min(cands, key=lambda c: (len(pretty(c)), sp.count_ops(c))) if cands else e


def _numeric_equal(a, b, x, tries: int = 4) -> bool:
    import random
    rnd = random.Random(1)
    for _ in range(tries):
        pt = sp.Rational(rnd.randint(2, 40), 7)
        try:
            va, vb = complex(sp.N(a.subs(x, pt))), complex(sp.N(b.subs(x, pt)))
        except (TypeError, ValueError):
            continue
        if abs(va - vb) > 1e-8 * max(1.0, abs(va)):
            return False
    return True


# --------------------------------------------------------------------------------------------------
# Integrals
# --------------------------------------------------------------------------------------------------

def _clean(e):
    """Replace SymPy's dummy variables (_u) with plain u for display."""
    try:
        reps = {s: sp.Symbol(s.name.lstrip("_") or "u") for s in e.free_symbols if isinstance(s, sp.Dummy)}
        return e.xreplace(reps) if reps else e
    except AttributeError:
        return e


def _p(e) -> str:
    return pretty(_clean(e))


def _atomic_result(rule):
    try:
        return sp.integrate(rule.integrand, rule.variable)
    except Exception:  # noqa: BLE001
        return None


def render_rule(rule, steps: list[Step], depth: int = 0, budget: list[int] | None = None) -> None:
    if budget is None:
        budget = [40]
    budget[0] -= 1
    if budget[0] < 0:
        return
    pad = "   " * min(depth, 3)
    name = type(rule).__name__
    v = rule.variable
    vn = _clean(v).name if hasattr(_clean(v), "name") else str(v)
    integrand = rule.integrand
    if name == "ConstantRule":
        steps.append(Step(f"{pad}The integrand is a constant: ∫ c d{vn} = c·{vn}.", f"{pad}∫ {_p(integrand)} d{vn} = {_p(integrand * v)}"))
    elif name == "ConstantTimesRule":
        steps.append(Step(f"{pad}Take the constant {_p(rule.constant)} outside the integral.", f"{pad}{_p(rule.constant)} · ∫ {_p(rule.other)} d{vn}"))
        render_rule(rule.substep, steps, depth + 1, budget)
    elif name == "PowerRule":
        res = _atomic_result(rule)
        steps.append(Step(
            f"{pad}Power rule: ∫ {vn}^n d{vn} = {vn}^(n+1) / (n+1), here n = {_p(rule.exp)}.",
            f"{pad}∫ {_p(integrand)} d{vn} = {_p(res) if res is not None else ''}"))
    elif name == "ReciprocalRule":
        steps.append(Step(f"{pad}The integral of 1/u is ln|u|.", f"{pad}∫ {_p(integrand)} d{vn} = ln|{_p(rule.base)}|"))
    elif name == "AddRule":
        steps.append(Step(f"{pad}Sum rule: integrate each term separately.", ""))
        for sub in rule.substeps:
            render_rule(sub, steps, depth + 1, budget)
    elif name == "URule":
        du = sp.diff(rule.u_func, v)
        steps.append(Step(
            f"{pad}Substitution: let u = {_p(rule.u_func)}. Then du = {_p(du)} d{vn}, which lets us rewrite the integral in terms of u.",
            f"{pad}∫ {_p(rule.substep.integrand)} du"))
        render_rule(rule.substep, steps, depth + 1, budget)
        steps.append(Step(f"{pad}Replace u by {_p(rule.u_func)} again.", ""))
    elif name == "PartsRule":
        steps.append(Step(
            f"{pad}Integration by parts: ∫ u dv = u·v − ∫ v du, choosing u = {_p(rule.u)} and dv = {_p(rule.dv)} d{vn}.",
            f"{pad}du = {_p(sp.diff(rule.u, v))} d{vn},   v = {_p(sp.integrate(rule.dv, v))}"))
        if rule.second_step is not None:
            render_rule(rule.second_step, steps, depth + 1, budget)
    elif name == "CyclicPartsRule":
        steps.append(Step(
            f"{pad}Integrate by parts repeatedly. The original integral reappears, so solve the resulting equation for it.", ""))
    elif name == "RewriteRule":
        steps.append(Step(f"{pad}Rewrite the integrand so a standard rule applies.", f"{pad}{_p(rule.rewritten)}"))
        render_rule(rule.substep, steps, depth + 1, budget)
    elif name == "AlternativeRule":
        render_rule(rule.alternatives[0], steps, depth, budget)
    elif name == "CompleteSquareRule":
        steps.append(Step(f"{pad}Complete the square in the denominator.", f"{pad}{_p(rule.rewritten)}"))
        render_rule(rule.substep, steps, depth + 1, budget)
    elif name == "TrigSubstitutionRule":
        steps.append(Step(f"{pad}Use a trigonometric substitution (the integrand contains a square root of a quadratic).", f"{pad}{_p(rule.theta)} substitution"))
        render_rule(rule.substep, steps, depth + 1, budget)
    elif name == "DontKnowRule":
        steps.append(Step(f"{pad}No simple textbook rule was found for {_p(integrand)}.", ""))
    else:
        res = _atomic_result(rule)
        label = {
            "ExpRule": "Exponential rule",
            "SinRule": "Standard integral of sine",
            "CosRule": "Standard integral of cosine",
            "TrigRule": "Standard trigonometric integral",
            "ArctanRule": "Standard integral giving an inverse tangent",
            "ArcsinRule": "Standard integral giving an inverse sine",
        }.get(name, "Standard integral")
        steps.append(Step(f"{pad}{label}.", f"{pad}∫ {_p(integrand)} d{vn} = {_p(res) if res is not None else '…'}"))


def antiderivative_steps(expr, x: sp.Symbol, steps: list[Step]):
    steps.append(Step(f"Find an antiderivative of the integrand with respect to {x.name}.", f"∫ {pretty(expr)} d{x.name}"))
    try:
        F = sp.integrate(expr, x)
    except Exception as exc:  # noqa: BLE001
        raise Unsupported("SymPy could not integrate this.") from exc
    if F.has(sp.Integral):
        raise Unsupported("This integral has no closed-form antiderivative that I can find.")
    try:
        rule = mi.integral_steps(expr, x)
        if type(rule).__name__ == "DontKnowRule":
            steps.append(Step("SymPy found the antiderivative, but there is no simple textbook-rule breakdown for it.", ""))
        else:
            render_rule(rule, steps)
    except Exception:  # noqa: BLE001 - explanation is best effort
        steps.append(Step("Apply standard integration rules (substitution, parts, standard forms).", ""))
    F = sp.simplify(F)
    check = sp.simplify(sp.diff(F, x) - expr)
    if check != 0 and not _numeric_equal(sp.diff(F, x), expr, x):
        raise Unsupported("Internal check failed: the antiderivative does not differentiate back to the integrand.")
    steps.append(Step("Add the constant of integration.", f"{pretty(F)} + C"))
    steps.append(Step("Check by differentiating the result: it must give back the integrand.", f"d/d{x.name}[{pretty(F)}] = {pretty(sp.simplify(sp.diff(F, x)))}  ✓"))
    return F


def definite_integral_steps(expr, x: sp.Symbol, a, b, steps: list[Step]):
    F = antiderivative_steps(expr, x, steps)
    steps.pop()  # drop the verification line; replaced by evaluation
    steps.pop()  # drop "+ C"
    steps.append(Step("For a definite integral the constant C cancels, so use F(x) without it.", f"F({x.name}) = {pretty(F)}"))
    try:
        Fb = sp.simplify(sp.limit(F, x, b) if b in (sp.oo, -sp.oo) else F.subs(x, b))
        Fa = sp.simplify(sp.limit(F, x, a) if a in (sp.oo, -sp.oo) else F.subs(x, a))
    except Exception as exc:  # noqa: BLE001
        raise Unsupported("Could not evaluate the antiderivative at the bounds.") from exc
    bad = any(v.has(sp.zoo) or v.has(sp.nan) or v in (sp.oo, -sp.oo) for v in (Fa, Fb))
    if bad:
        raise Unsupported("The integral is improper or diverges (the antiderivative is not finite at a bound); not handled step by step.")
    steps.append(Step(
        "Evaluate F at the upper and lower bounds and subtract: ∫ from a to b = F(b) − F(a).",
        f"F({pretty(b)}) = {pretty(Fb)}\nF({pretty(a)}) = {pretty(Fa)}"))
    res = sp.simplify(Fb - Fa)
    steps.append(Step("Subtract.", f"{pretty(Fb)} − ({pretty(Fa)}) = {pretty(res)}"))
    try:
        truth = sp.integrate(expr, (x, a, b))
        if not truth.has(sp.Integral) and sp.N(truth - res, 20) != 0 and abs(complex(sp.N(truth - res))) > 1e-9:
            raise Unsupported("The integrand has a discontinuity inside the interval; the simple F(b) − F(a) method is not valid.")
    except TypeError:
        pass
    return res


# --------------------------------------------------------------------------------------------------
# Limits
# --------------------------------------------------------------------------------------------------

def _is_finite_number(v) -> bool:
    return v.is_number and v.is_finite and not v.has(sp.nan) and not v.has(sp.zoo)


def limit_steps(expr, x: sp.Symbol, a, direction: str, steps: list[Step]):
    """Returns (value, dne). `value` is a SymPy object (may be oo / -oo)."""
    arrow = f"{x.name} → {pretty(a)}{direction}"
    steps.append(Step(f"We want the limit as {arrow}.", f"lim({arrow}) {pretty(expr)}"))
    dir_arg = {"+": "+", "-": "-", "": "+-"}[direction]
    try:
        if dir_arg == "+-":
            left = sp.limit(expr, x, a, "-")
            right = sp.limit(expr, x, a, "+")
            dne = left != right
            truth = right
        else:
            truth = sp.limit(expr, x, a, dir_arg)
            dne = False
            left = right = truth
    except Exception as exc:  # noqa: BLE001
        raise Unsupported("SymPy could not evaluate this limit.") from exc
    if truth.has(sp.Limit):
        raise Unsupported("SymPy could not evaluate this limit.")

    if a in (sp.oo, -sp.oo):
        _limit_at_infinity(expr, x, a, steps)
    else:
        direct = None
        try:
            direct = expr.subs(x, a)
        except Exception:  # noqa: BLE001
            direct = None
        if direct is not None and _is_finite_number(sp.simplify(direct)) and not dne:
            steps.append(Step("The function is continuous at that point, so substitute directly.", f"{pretty(expr.subs(x, a))} = {pretty(sp.simplify(direct))}"))
        else:
            _indeterminate_steps(expr, x, a, steps, truth, dne, left, right)
    if dne:
        steps.append(Step("The left-hand and right-hand limits are different, so the limit does not exist.", f"left: {pretty(left)},  right: {pretty(right)}"))
        return sp.nan, True
    steps.append(Step("Limit.", f"{pretty(truth)}"))
    return truth, False


def _limit_at_infinity(expr, x, a, steps: list[Step]) -> None:
    num, den = sp.fraction(sp.together(expr))
    try:
        pn, pd = sp.Poly(num, x), sp.Poly(den, x)
    except sp.PolynomialError:
        steps.append(Step("Think about what each part of the expression does as x grows without bound.", ""))
        return
    dn, dd = pn.degree(), pd.degree()
    ln, ld = pn.LC(), pd.LC()
    steps.append(Step(
        "For a rational function as x → ±∞ only the highest powers matter. Compare the degrees of the numerator and the denominator.",
        f"degree of numerator = {dn},  degree of denominator = {dd}"))
    if dn < dd:
        steps.append(Step("The denominator grows faster, so the fraction shrinks to 0.", ""))
    elif dn == dd:
        steps.append(Step("The degrees are equal, so the limit is the ratio of the leading coefficients.", f"{pretty(ln)} / {pretty(ld)} = {pretty(sp.simplify(ln / ld))}"))
    else:
        steps.append(Step("The numerator grows faster, so the fraction grows without bound (the sign depends on the leading terms and on the direction).", ""))


def _indeterminate_steps(expr, x, a, steps, truth, dne, left, right) -> None:
    num, den = sp.fraction(sp.together(expr))
    try:
        n0, d0 = sp.simplify(num.subs(x, a)), sp.simplify(den.subs(x, a))
    except Exception:  # noqa: BLE001
        n0 = d0 = None
    if n0 == 0 and d0 == 0:
        steps.append(Step("Direct substitution gives 0/0, which is indeterminate (it does not tell us the limit). We need another approach.", f"numerator → {pretty(n0)},  denominator → {pretty(d0)}"))
        cancelled = sp.cancel(sp.together(expr))
        fn, fd = sp.factor(num), sp.factor(den)
        if sp.simplify(cancelled - expr) == 0 and pretty(sp.fraction(cancelled)[1]) != pretty(den):
            steps.append(Step("Factorise the numerator and denominator and cancel the common factor (allowed because x ≠ the limit point while taking a limit).", f"({pretty(fn)}) / ({pretty(fd)}) = {pretty(cancelled)}"))
            steps.append(Step("Now substitute again.", f"{pretty(cancelled.subs(x, a)) if not cancelled.subs(x, a).has(sp.zoo) else pretty(truth)}"))
        else:
            dn_, dd_ = sp.diff(num, x), sp.diff(den, x)
            steps.append(Step(
                "Use L'Hôpital's rule: when we get 0/0 we can differentiate the numerator and the denominator separately and try again.",
                f"lim ({pretty(dn_)}) / ({pretty(dd_)})"))
            nxt = sp.simplify(dn_ / dd_)
            steps.append(Step("Substitute into the new fraction.", f"{pretty(nxt.subs(x, a)) if not nxt.subs(x, a).has(sp.zoo, sp.nan) else pretty(truth)}"))
    elif d0 == 0 and n0 not in (None, 0):
        steps.append(Step(
            "The denominator tends to 0 while the numerator does not, so the expression grows without bound; check the sign on each side.",
            f"left: {pretty(left)},  right: {pretty(right)}"))
    else:
        steps.append(Step("Direct substitution is not enough here; evaluate the limit by simplifying or by looking at each side.", f"left: {pretty(left)},  right: {pretty(right)}"))
