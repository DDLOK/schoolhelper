"""Simplify / expand / factor / evaluate-a-number, with steps."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import sympy as sp

from app.math_engine.algebra import Unsupported
from app.math_engine.fmt import pretty, pretty_unordered
from app.math_engine.models import Step
from app.math_engine.parser import ParseError, parse_unevaluated

# --------------------------------------------------------------------------------------------------
# Order-of-operations evaluator for pure numbers
# --------------------------------------------------------------------------------------------------


@dataclass
class _Node:
    kind: str                       # num | add | muldiv | pow | func | neg
    val: Optional[sp.Basic] = None  # for num
    name: str = ""                  # for func
    kids: list = field(default_factory=list)   # add: [(sign, node)], muldiv: [(op, node)], pow: [base, exp], func/neg: [arg]


def _build(e) -> _Node:
    if e.is_Number or e in (sp.pi, sp.E):
        return _Node("num", val=e)
    if e.is_Add:
        kids = []
        for a in e.args:
            if a.is_Mul and len(a.args) == 2 and a.args[0] == -1:
                kids.append(("-", _build(a.args[1])))
            elif a.is_Number and a < 0:
                kids.append(("-", _Node("num", val=-a)))
            else:
                kids.append(("+", _build(a)))
        return _Node("add", kids=kids)
    if e.is_Mul:
        if len(e.args) == 2 and e.args[0] == -1:
            return _Node("neg", kids=[_build(e.args[1])])
        items: list = []
        _flatten_mul(e, items, "*")
        return _Node("muldiv", kids=items)
    if e.is_Pow:
        b, ex = e.args
        if ex == -1:
            return _Node("muldiv", kids=[("*", _Node("num", val=sp.Integer(1))), ("/", _build(b))])
        if ex == sp.Rational(1, 2):
            return _Node("func", name="√", kids=[_build(b)])
        return _Node("pow", kids=[_build(b), _build(ex)])
    if len(e.args) == 1:
        return _Node("func", name=type(e).__name__.replace("log", "ln"), kids=[_build(e.args[0])])
    raise Unsupported("Unsupported element in the arithmetic expression.")


def _flatten_mul(e, items: list, op: str) -> None:
    if e.is_Mul:
        for i, a in enumerate(e.args):
            _flatten_mul(a, items, op if i == 0 else "*")
        return
    if e.is_Pow and e.args[1] == -1:
        items.append(("/", _build(e.args[0])))
        return
    items.append((op, _build(e)))


def _show(n: _Node, parent: str = "") -> str:
    if n.kind == "num":
        s = pretty(n.val)
        return f"({s})" if (n.val.is_number and n.val < 0 and parent in ("mul", "pow", "neg", "func")) else s
    if n.kind == "neg":
        inner = _show(n.kids[0], "neg")
        return "−" + (f"({inner})" if n.kids[0].kind in ("add",) else inner)
    if n.kind == "add":
        out = ""
        for i, (sign, k) in enumerate(n.kids):
            txt = _show(k, "add")
            if i == 0:
                out = ("−" if sign == "-" else "") + txt
            else:
                out += f" {'−' if sign == '-' else '+'} {txt}"
        return f"({out})" if parent in ("mul", "pow", "neg") else out
    if n.kind == "muldiv":
        out = ""
        for i, (op, k) in enumerate(n.kids):
            txt = _show(k, "mul")
            if k.kind == "add":
                txt = txt if txt.startswith("(") else f"({txt})"
            if i == 0:
                out = txt
            else:
                out += f" {'·' if op == '*' else '÷'} {txt}"
        return f"({out})" if parent in ("pow",) else out
    if n.kind == "pow":
        b = _show(n.kids[0], "pow")
        e = _show(n.kids[1], "pow")
        if n.kids[0].kind != "num":
            b = b if b.startswith("(") else f"({b})"
        return f"{b}^{e}"
    if n.kind == "func":
        return f"{n.name}({_show(n.kids[0], 'func')})"
    return "?"


def _all_num(kids) -> bool:
    return all((k[1] if isinstance(k, tuple) else k).kind == "num" for k in kids)


_PRIORITY = {"func": 0, "pow": 0, "neg": 0, "muldiv": 1, "add": 2}


def _find_redex(n: _Node, path=()) -> list:
    out = []
    if n.kind == "num":
        return out
    if _all_num(n.kids):
        out.append((_PRIORITY[n.kind], path, n))
    for i, k in enumerate(n.kids):
        child = k[1] if isinstance(k, tuple) else k
        out.extend(_find_redex(child, path + (i,)))
    return out


def _compute(n: _Node) -> sp.Basic:
    if n.kind == "neg":
        return -n.kids[0].val
    if n.kind == "pow":
        return n.kids[0].val ** n.kids[1].val
    if n.kind == "func":
        v = n.kids[0].val
        fn = {"√": sp.sqrt, "sin": sp.sin, "cos": sp.cos, "tan": sp.tan, "ln": sp.log, "exp": sp.exp, "Abs": sp.Abs}.get(n.name)
        if fn is None:
            raise Unsupported("Unsupported function in the arithmetic expression.")
        return fn(v)
    if n.kind == "muldiv":
        acc = n.kids[0][1].val
        for op, k in n.kids[1:]:
            if op == "/":
                if k.val == 0:
                    raise Unsupported("Division by zero in the expression.")
                acc = acc / k.val
            else:
                acc = acc * k.val
        return acc
    if n.kind == "add":
        total = sp.Integer(0)
        for sign, k in n.kids:
            total += k.val if sign == "+" else -k.val
        return total
    raise Unsupported("Cannot evaluate.")


def _replace(n: _Node, path: tuple, new: _Node) -> _Node:
    if not path:
        return new
    i = path[0]
    kids = list(n.kids)
    if isinstance(kids[i], tuple):
        kids[i] = (kids[i][0], _replace(kids[i][1], path[1:], new))
    else:
        kids[i] = _replace(kids[i], path[1:], new)
    return _Node(n.kind, n.val, n.name, kids)


_DESC = {
    "pow": "Evaluate the power.",
    "func": "Evaluate the root/function.",
    "neg": "Apply the minus sign.",
    "muldiv": "Do the multiplications and divisions (left to right).",
    "add": "Do the additions and subtractions (left to right).",
}


def arithmetic_steps(text: str, steps: list[Step]) -> sp.Basic:
    try:
        tree = _build(parse_unevaluated(text))
    except (ParseError, Unsupported):
        raise
    steps.append(Step("Work in the order: brackets, powers and roots, multiplication/division, then addition/subtraction.", _show(tree)))
    guard = 0
    while tree.kind != "num" and guard < 40:
        guard += 1
        redexes = sorted(_find_redex(tree), key=lambda r: (r[0], r[1]))
        if not redexes:
            break
        _, path, node = redexes[0]
        before = _show(node)
        value = _compute(node)
        tree = _replace(tree, path, _Node("num", val=value))
        steps.append(Step(_DESC[node.kind], f"{before} = {pretty(value)}\n→ {_show(tree)}" if tree.kind != "num" else f"{before} = {pretty(value)}"))
    return tree.val if tree.kind == "num" else sp.sympify(0)


# --------------------------------------------------------------------------------------------------
# Expand / factor / simplify
# --------------------------------------------------------------------------------------------------

def _paren(e) -> str:
    s = pretty(e)
    return f"({s})" if e.is_Add or (e.is_number and e < 0) else s


def expand_steps(expr, steps: list[Step]):
    result = sp.expand(expr)
    steps.append(Step("Expand the brackets.", pretty(expr)))
    if expr.is_Pow and expr.exp.is_Integer and expr.exp > 1 and expr.base.is_Add:
        n = int(expr.exp)
        if n <= 4:
            steps.append(Step(
                f"Write the power as {n} identical brackets multiplied together.",
                " · ".join(f"({pretty(expr.base)})" for _ in range(n))))
        steps.append(Step("Multiply out term by term (for squares this is the pattern (a ± b)² = a² ± 2ab + b²).", ""))
    elif expr.is_Mul and sum(1 for a in expr.args if a.is_Add) >= 1:
        adds = [a for a in expr.args if a.is_Add]
        others = [a for a in expr.args if not a.is_Add]
        if len(adds) == 2 and not others:
            a, b = adds
            products = " + ".join(f"{_paren(p)}·{_paren(q)}" for p in a.as_ordered_terms() for q in b.as_ordered_terms())
            steps.append(Step("Multiply every term in the first bracket by every term in the second bracket.", products))
        else:
            steps.append(Step("Multiply every term inside the bracket(s) by the factor(s) outside (distributive law).", ""))
    steps.append(Step("Collect like terms.", pretty(result)))
    return result


def _two_numbers(a: int, b: int, c: int) -> Optional[tuple[int, int]]:
    """For a x² + b x + c: two integers p, q with p·q = a·c and p + q = b."""
    ac = a * c
    if ac == 0:
        return None
    for p in range(-abs(ac), abs(ac) + 1):
        if p != 0 and ac % p == 0 and p + ac // p == b:
            return p, ac // p
    return None


def factor_steps(expr, var: Optional[sp.Symbol], steps: list[Step]):
    result = sp.factor(expr)
    steps.append(Step("Factorise the expression.", pretty(expr)))
    if result == expr or pretty(result) == pretty(expr):
        steps.append(Step("It cannot be factorised any further using whole numbers or fractions.", ""))
        return expr
    gcd_part = sp.gcd_terms(expr)
    content = sp.Poly(sp.expand(expr), var).content() if var is not None and expr.is_polynomial(var) else None
    if content is not None and content != 1:
        steps.append(Step("Take out the common numerical factor first.", f"{pretty(content)}({pretty(sp.expand(expr / content))})"))
    elif gcd_part != expr and gcd_part.is_Mul:
        steps.append(Step("Take out the common factor.", pretty(gcd_part)))
    if var is not None and expr.is_polynomial(var):
        p = sp.Poly(sp.expand(expr / (content if content not in (None, 0) else 1)), var)
        if p.degree() == 2 and all(c.is_Integer for c in p.all_coeffs()):
            a, b, c = [int(v) for v in p.all_coeffs()]
            if len(p.terms()) == 2 and b == 0 and a > 0 and c < 0 and sp.sqrt(a).is_Integer and sp.sqrt(-c).is_Integer:
                steps.append(Step("This is a difference of two squares: a² − b² = (a − b)(a + b).", ""))
            else:
                pair = _two_numbers(a, b, c)
                if pair:
                    steps.append(Step(
                        f"Find two numbers that multiply to a·c = {a * c} and add to b = {b}: they are {pair[0]} and {pair[1]}.",
                        pretty_unordered(sp.Add(a * var ** 2, pair[0] * var, pair[1] * var, c, evaluate=False))))
                    steps.append(Step("Group in pairs and take out common factors, then take out the common bracket.", ""))
    steps.append(Step("Result.", pretty(result)))
    return result


def simplify_steps(expr, var: Optional[sp.Symbol], steps: list[Step]):
    steps.append(Step("Simplify the expression.", pretty(expr)))
    num, den = sp.fraction(sp.together(expr))
    if den != 1 and den.has(*(expr.free_symbols or {sp.Symbol("x")})):
        combined = sp.together(expr)
        if pretty(combined) != pretty(expr):
            steps.append(Step("Combine everything into a single fraction.", pretty(combined)))
        fn, fd = sp.factor(num), sp.factor(den)
        steps.append(Step("Factorise the numerator and the denominator.", f"({pretty(fn)}) / ({pretty(fd)})"))
        cancelled = sp.cancel(combined)
        if pretty(cancelled) != pretty(combined):
            steps.append(Step("Cancel factors that appear in both the numerator and the denominator.", pretty(cancelled)))
            zeros = [r for r in sp.solve(den, var) if r.is_real] if var is not None else []
            if zeros:
                steps.append(Step(
                    "The original expression is not defined where the denominator is 0, so the simplification holds for:",
                    ", ".join(f"{var.name} ≠ {pretty(z)}" for z in zeros)))
        result = sp.simplify(cancelled)
    else:
        expanded = sp.expand(expr)
        if pretty(expanded) != pretty(expr):
            steps.append(Step("Expand brackets and collect like terms.", pretty(expanded)))
        result = sp.simplify(expanded)
        if pretty(result) != pretty(expanded):
            steps.append(Step("Simplify further using algebraic or trigonometric identities.", pretty(result)))
    steps.append(Step("Result.", pretty(result)))
    return result
