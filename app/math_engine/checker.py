"""Check a typed answer (and optionally the working) against the solver's reference.

Verdicts: correct, correct_rounded (matches to the decimals you typed), partial, incorrect, plus
unparsed_answer / unparsed_problem / cannot_check when no honest verdict is possible.
"""

from __future__ import annotations

import random
import re
from typing import Optional

import sympy as sp

from app.math_engine import parser as P
from app.math_engine.fmt import pretty, pretty_set
from app.math_engine.models import (
    STATUS_UNPARSED,
    V_CANNOT_CHECK,
    V_CORRECT,
    V_CORRECT_ROUNDED,
    V_INCORRECT,
    V_PARTIAL,
    V_UNPARSED_ANSWER,
    V_UNPARSED_PROBLEM,
    CheckResult,
    Reference,
)
from app.math_engine.solver import solve_problem

_NONE_RE = re.compile(r"^(no\s+(real\s+)?(solutions?|roots?|zeros?)|none|∅|empty(\s+set)?|no\s+answer)$", re.I)
_ALL_RE = re.compile(r"^(all\s+real(\s+numbers)?|every\s+real(\s+number)?|any\s+real(\s+number)?|identity|infinitely\s+many(\s+solutions)?|ℝ|reals?)$", re.I)
_DNE_RE = re.compile(r"^(dne|does\s*not\s*exist|d\.n\.e\.?|no\s+limit|limit\s+does\s*not\s*exist)$", re.I)


class AnswerParseError(Exception):
    pass


# --------------------------------------------------------------------------------------------------
# Numeric / symbolic equivalence
# --------------------------------------------------------------------------------------------------

def exprs_equivalent(a, b, tries: int = 8) -> bool:
    d = a - b
    if d == 0:
        return True
    syms = d.free_symbols
    if not syms:
        try:
            return abs(complex(sp.N(d, 30))) < 1e-12
        except (TypeError, ValueError):
            return False
    try:
        if sp.simplify(d) == 0:
            return True
    except Exception:  # noqa: BLE001
        pass
    rnd = random.Random(7)
    ok = 0
    for _ in range(tries * 3):
        pt = {s: sp.Rational(rnd.randint(3, 97), rnd.randint(5, 23)) * rnd.choice([1, -1]) for s in syms}
        try:
            dv = complex(sp.N(d.subs(pt), 30))
            scale = max(1.0, abs(complex(sp.N(a.subs(pt), 30))))
        except (TypeError, ValueError, ZeroDivisionError):
            continue
        if dv != dv or abs(dv) == float("inf"):
            continue
        if abs(dv) > 1e-9 * scale:
            return False
        ok += 1
        if ok >= tries:
            return True
    return ok >= 3


def _fmt_user(v) -> str:
    if v.has(sp.Float):
        return f"{float(v):.6g}"
    return pretty(v)


def _decimals_in(text: str) -> int:
    best = 0
    for m in re.finditer(r"\d*\.(\d+)", text):
        best = max(best, len(m.group(1)))
    return best


def _match(u, r, decimals: int, tolerance: Optional[float]) -> Optional[str]:
    """'exact', 'rounded' or None. u is the user's value, r the reference value."""
    if u.free_symbols or r.free_symbols:
        return "exact" if exprs_equivalent(u, r) else None
    try:
        diff = abs(complex(sp.N(u - r, 40)))
    except (TypeError, ValueError):
        return None
    if diff < 1e-12:
        return "exact"
    tol = 0.0
    if decimals > 0:
        tol = 0.5 * 10 ** (-decimals) * (1 + 1e-9)
    if tolerance:
        tol = max(tol, tolerance)
    if tol and diff <= tol:
        return "rounded"
    return None


def _hint_value(u, r) -> Optional[str]:
    """One short hint explaining how a wrong value u relates to the correct value r."""
    try:
        if u.free_symbols or r.free_symbols:
            if exprs_equivalent(u, -r):
                return "It is the negative of a correct value, so check a sign."
            return None
        uf, rf = complex(sp.N(u)), complex(sp.N(r))
        if abs(uf + rf) < 1e-9 and abs(rf) > 1e-12:
            return "It is the negative of a correct value, so check a sign."
        if abs(rf) > 1e-12 and abs(uf) > 1e-12 and abs(uf * rf - 1) < 1e-9:
            return "It is the reciprocal of a correct value; check which way a fraction should go."
        if abs(rf) > 1e-12:
            ratio = uf / rf
            for k in (2, 3, 4, 5, 10):
                if abs(ratio - k) < 1e-9:
                    return f"It is {k} times a correct value; check a multiplication or a missed division."
                if abs(ratio - 1 / k) < 1e-9:
                    return f"It is 1/{k} of a correct value; check a division or a missed multiplication."
        diff = uf - rf
        if abs(diff.imag) < 1e-12 and abs(diff.real - round(diff.real)) < 1e-9 and 0 < abs(diff.real) <= 12:
            k = int(round(diff.real))
            return f"It is {abs(k)} {'more' if k > 0 else 'less'} than a correct solution; check for an adding or subtracting slip."
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return None


# --------------------------------------------------------------------------------------------------
# Parsing the user's answer
# --------------------------------------------------------------------------------------------------

def _prep(text: str) -> str:
    t = text.strip()
    t = re.sub(r"\b(rad(ians?)?)\b", "", t, flags=re.I)
    t = t.replace("ℝ", " reals ")
    return t


def _expand_pm(piece: str) -> list[str]:
    if "±" in piece or "+-" in piece:
        base = piece.replace("+-", "±")
        return [base.replace("±", "+", 1), base.replace("±", "-", 1)] if "±" in base else [piece]
    return [piece]


def parse_value_list(text: str, degrees_default: bool) -> tuple[list, int, str]:
    """Returns (values, max decimals typed, special) where special is '', 'none' or 'all'."""
    raw = _prep(text)
    low = raw.strip().strip(".").strip()
    if _NONE_RE.match(low):
        return [], 0, "none"
    if _ALL_RE.match(low):
        return [], 0, "all"
    decimals = _decimals_in(raw)
    has_deg_marker = bool(re.search(r"°|deg|pi|π", raw, re.I))
    t = raw.replace("∈", " ").replace("{", " ").replace("}", " ")
    t = re.sub(r"\band\b", ",", t, flags=re.I)
    t = re.sub(r"\bor\b", ",", t, flags=re.I)
    pieces = P.split_top_level(t, ",;\n")
    values = []
    for piece in pieces:
        for alt in _expand_pm(piece):
            alt = re.sub(r"^\s*[A-Za-z]\w*\s*(?:=|≈)\s*", "", alt)
            alt = alt.replace("≈", " ")
            if "=" in alt:
                raise AnswerParseError(f"Could not read “{piece.strip()}”: more than one '=' in a single answer.")
            try:
                val = P.parse_math(P.normalize(alt))
            except P.ParseError as exc:
                raise AnswerParseError(f"Could not read “{alt.strip()}”: {exc}") from exc
            if degrees_default and not has_deg_marker:
                val = val * sp.pi / 180
            values.append(val)
    if not values:
        raise AnswerParseError("There is no answer in the box.")
    return values, decimals, ""


# --------------------------------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------------------------------

def check_answer(problem_text: str, answer_text: str, working_text: str = "", tolerance: Optional[float] = None) -> CheckResult:
    if not answer_text.strip() and not working_text.strip():
        return CheckResult(verdict=V_CANNOT_CHECK, headline="Type your answer first.")
    sol, ref = solve_problem(problem_text)
    if ref is None:
        if sol.status == STATUS_UNPARSED:
            return CheckResult(
                verdict=V_UNPARSED_PROBLEM,
                headline="I can't check this one: I couldn't turn the problem into SymPy.",
                details=[sol.message, "Nothing was guessed. If the problem text is garbled, retype it in the paste box using plain text such as  x^2 - 5x + 6 = 0."])
        return CheckResult(verdict=V_CANNOT_CHECK, headline="I can't check this type of problem automatically.", details=[sol.message])
    try:
        if answer_text.strip():
            res = _dispatch(ref, answer_text, tolerance)
        else:
            res = CheckResult(verdict=V_CANNOT_CHECK, headline="No final answer was entered, only working.")
    except AnswerParseError as exc:
        res = CheckResult(
            verdict=V_UNPARSED_ANSWER,
            headline="I couldn't read your answer.",
            details=[str(exc), "Use plain text such as  x = 3,  x = 2 or x = 5,  (x-1)(x+2),  sqrt(2)/2,  x > 3  or  (3, oo)."])
    if working_text.strip():
        try:
            from app.math_engine.working import check_working
            fb, bad = check_working(ref, working_text)
            res.step_feedback = fb
            res.first_bad_step = bad
        except Exception as exc:  # noqa: BLE001 - the final-answer verdict must survive
            res.step_feedback = [f"(I couldn't check your working: {type(exc).__name__}.)"]
    return res


def _dispatch(ref: Reference, answer: str, tol: Optional[float]) -> CheckResult:
    at = ref.answer_type
    if at == "values":
        return _check_values(ref, answer, tol)
    if at == "tuples":
        return _check_tuples(ref, answer, tol)
    if at == "expr":
        return _check_expr(ref, answer, tol)
    if at == "antiderivative":
        return _check_antiderivative(ref, answer)
    if at == "set":
        return _check_set(ref, answer, tol)
    if at == "none":
        low = answer.strip().lower()
        if _ALL_RE.match(low):
            return CheckResult(verdict=V_CORRECT, headline="✓ Correct: the system has infinitely many solutions.")
        return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct.", details=["This system does not have a single answer; think about whether the equations are really different."])
    return CheckResult(verdict=V_CANNOT_CHECK, headline="I can't check this type of answer automatically.")


# --- values ---------------------------------------------------------------------------------------

def _check_values(ref: Reference, answer: str, tol: Optional[float]) -> CheckResult:
    var = ref.var
    unit_deg = ref.degrees and ref.problem is not None and ref.problem.domain is not None
    values, decimals, special = parse_value_list(answer, unit_deg)
    if ref.all_reals:
        if special == "all":
            return CheckResult(verdict=V_CORRECT, headline="✓ Correct: every real number works.")
        return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct.",
                           details=["Look again: after simplifying, do the two sides turn out to be identical?"])
    if ref.no_solution:
        if special == "none":
            return CheckResult(verdict=V_CORRECT, headline="✓ Correct: there is no real solution.")
        bad = _substitution_failures(ref, values)
        return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct: this equation has no real solution.",
                           details=bad or ["Try substituting your value back into the original equation: it will not balance."])
    if special:
        return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct.", details=["The equation does have solutions; check your working."])
    if not ref.finite:
        return _check_infinite_family(ref, values)
    return _compare_value_sets(ref, values, decimals, tol, unit_deg)


def _substitution_failures(ref: Reference, values: list) -> list[str]:
    eq = ref.equation
    out = []
    for v in values[:4]:
        try:
            left = sp.simplify(eq.lhs.subs(ref.var, v))
            right = sp.simplify(eq.rhs.subs(ref.var, v))
            if abs(complex(sp.N(left - right))) > 1e-9:
                out.append(f"{ref.var.name} = {_fmt_user(v)} gives left = {_fmt_user(left)} but right = {_fmt_user(right)}, so it does not satisfy the equation.")
        except (TypeError, ValueError):
            continue
    return out


def _compare_value_sets(ref: Reference, values: list, decimals: int, tol: Optional[float], unit_deg: bool) -> CheckResult:
    refs = list(ref.values)
    users: list = []
    for v in values:
        if not any(_match(v, w, 0, None) for w in users):
            users.append(v)
    matched_refs: set[int] = set()
    matched_users: set[int] = set()
    used_rounding = False
    for ui, u in enumerate(users):
        for ri, r in enumerate(refs):
            m = _match(u, r, decimals, tol)
            if m and ri not in matched_refs:
                matched_refs.add(ri)
                matched_users.add(ui)
                used_rounding = used_rounding or m == "rounded"
                break
    extras = [u for i, u in enumerate(users) if i not in matched_users]
    missing = [r for i, r in enumerate(refs) if i not in matched_refs]
    name = ref.var.name
    if not extras and not missing:
        if used_rounding:
            return CheckResult(
                verdict=V_CORRECT_ROUNDED, headline="✓ Correct (as a rounded decimal).",
                details=[f"Your values agree with the exact answer to the {decimals} decimal place(s) you gave. "
                         "Check that this is the rounding the question asks for."])
        return CheckResult(verdict=V_CORRECT, headline="✓ Correct!")
    details: list[str] = []
    if not extras and missing:
        details.append(f"You have {len(matched_refs)} of the {len(refs)} solutions. Is there another value that also works?")
        return CheckResult(verdict=V_PARTIAL, headline="Partly correct: some solutions are missing.", details=details)
    for u in extras:
        bad = _substitution_failures(ref, [u])
        if bad:
            details.extend(bad)
        else:
            details.append(f"{name} = {_fmt_user(u)} does satisfy the equation, but it is not among the solutions I found; check the restrictions or the interval in the question.")
        if refs:
            nearest = min(refs, key=lambda r: _distance(u, r))
            h = _hint_value(u, nearest)
            if h:
                details.append(h)
    if matched_refs:
        head = "Partly correct: one or more of your values are wrong."
        verdict = V_PARTIAL
        details.insert(0, f"{len(matched_refs)} of your values {'is' if len(matched_refs) == 1 else 'are'} right.")
    else:
        head = "✗ Not correct."
        verdict = V_INCORRECT
    if missing and matched_refs:
        details.append("You are also missing at least one solution.")
    return CheckResult(verdict=verdict, headline=head, details=details)


def _distance(u, r) -> float:
    try:
        return abs(complex(sp.N(u - r)))
    except (TypeError, ValueError):
        return 1e9


def _check_infinite_family(ref: Reference, values: list) -> CheckResult:
    eq = ref.equation
    good, bad = [], []
    for v in values:
        try:
            resid = abs(complex(sp.N((eq.lhs - eq.rhs).subs(ref.var, v), 30)))
        except (TypeError, ValueError):
            resid = 1
        (good if resid < 1e-9 else bad).append(v)
    if bad:
        return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct.",
                           details=[f"{ref.var.name} = {pretty(v)} does not satisfy the equation." for v in bad])
    return CheckResult(
        verdict=V_PARTIAL, headline="Every value you gave is a valid solution.",
        details=["This equation has infinitely many solutions, so I can only confirm that your values work, not that you found all of them."])


# --- tuples ---------------------------------------------------------------------------------------

def parse_tuple_answer(text: str, unknowns: list) -> tuple[list[dict], int]:
    t = P.normalize(_prep(text))
    decimals = _decimals_in(text)
    parts = [p.strip() for p in re.split(r"\s+or\s+|;|\n", t) if p.strip()]
    names = sorted(unknowns, key=lambda s: s.name)
    sols: list[dict] = []
    for part in parts:
        part = part.strip().strip("(){}[]").strip()
        pieces = P.split_top_level(part, ",")
        d: dict = {}
        if any("=" in p for p in pieces):
            for p in pieces:
                m = re.match(r"^\s*([A-Za-z])\s*=\s*(.+)$", p)
                if not m:
                    raise AnswerParseError(f"Could not read “{p}”: expected something like  x = 2.")
                sym = next((u for u in names if u.name == m.group(1)), None)
                if sym is None:
                    raise AnswerParseError(f"“{m.group(1)}” is not one of the unknowns ({', '.join(u.name for u in names)}).")
                try:
                    d[sym] = P.parse_math(m.group(2))
                except P.ParseError as exc:
                    raise AnswerParseError(str(exc)) from exc
        else:
            if len(pieces) != len(names):
                raise AnswerParseError(f"Expected {len(names)} values (for {', '.join(u.name for u in names)}) but found {len(pieces)}.")
            for sym, p in zip(names, pieces):
                try:
                    d[sym] = P.parse_math(p)
                except P.ParseError as exc:
                    raise AnswerParseError(str(exc)) from exc
        sols.append(d)
    if not sols:
        raise AnswerParseError("There is no answer in the box.")
    return sols, decimals


def _check_tuples(ref: Reference, answer: str, tol: Optional[float]) -> CheckResult:
    low = answer.strip().lower()
    if ref.no_solution:
        if _NONE_RE.match(low):
            return CheckResult(verdict=V_CORRECT, headline="✓ Correct: the system has no solution.")
        return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct: the equations contradict each other.")
    if _NONE_RE.match(low) or _ALL_RE.match(low):
        return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct: this system does have a solution.")
    sols, decimals = parse_tuple_answer(answer, ref.unknowns)
    incomplete = [s for s in sols if set(s) != set(ref.unknowns)]
    if incomplete:
        raise AnswerParseError("Give a value for every unknown, e.g.  " + ", ".join(f"{u.name} = …" for u in ref.unknowns))
    refs = ref.tuples
    rounded = False

    def same(a: dict, b: dict) -> Optional[str]:
        res = None
        for k in ref.unknowns:
            m = _match(a[k], b[k], decimals, tol)
            if not m:
                return None
            if m == "rounded":
                res = "rounded"
        return res or "exact"

    matched: set[int] = set()
    unmatched_user = []
    for s in sols:
        hit = False
        for i, r in enumerate(refs):
            m = same(s, r)
            if m and i not in matched:
                matched.add(i)
                rounded = rounded or m == "rounded"
                hit = True
                break
        if not hit:
            unmatched_user.append(s)
    if len(matched) == len(refs) and not unmatched_user:
        if rounded:
            return CheckResult(verdict=V_CORRECT_ROUNDED, headline="✓ Correct (as rounded decimals).")
        return CheckResult(verdict=V_CORRECT, headline="✓ Correct!")
    details = []
    for s in unmatched_user:
        # per-unknown feedback against the closest reference solution
        closest = min(refs, key=lambda r: sum(_distance(s[k], r[k]) for k in ref.unknowns))
        good = [k.name for k in ref.unknowns if _match(s[k], closest[k], decimals, tol)]
        bad = [k.name for k in ref.unknowns if not _match(s[k], closest[k], decimals, tol)]
        if good:
            details.append(f"{', '.join(good)} {'is' if len(good) == 1 else 'are'} right, but {', '.join(bad)} {'is' if len(bad) == 1 else 'are'} not.")
        for k in ref.unknowns:
            if k.name in bad:
                h = _hint_value(s[k], closest[k])
                if h:
                    details.append(f"{k.name}: {h}")
        sub = _tuple_failures(ref, s)
        details.extend(sub)
        swapped = [k for k in ref.unknowns]
        if len(swapped) == 2:
            a, b = swapped
            if _match(s[a], closest[b], decimals, tol) and _match(s[b], closest[a], decimals, tol):
                details.append("It looks like the two values are swapped between the unknowns.")
    if len(refs) > 1 and matched:
        return CheckResult(verdict=V_PARTIAL, headline="Partly correct.", details=details + ["This system has more than one solution; make sure you list them all."])
    if len(matched) < len(refs) and not unmatched_user:
        return CheckResult(verdict=V_PARTIAL, headline="Partly correct: some solutions are missing.", details=["This system has more than one solution."])
    return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct.", details=details)


def _tuple_failures(ref: Reference, s: dict) -> list[str]:
    out = []
    for i, e in enumerate(ref.equation, 1):
        try:
            l, r = sp.simplify(e.lhs.subs(s)), sp.simplify(e.rhs.subs(s))
            if abs(complex(sp.N(l - r))) > 1e-9:
                out.append(f"Equation ({i}) fails for your values: left = {pretty(l)}, right = {pretty(r)}.")
        except (TypeError, ValueError):
            continue
    return out


# --- expressions ----------------------------------------------------------------------------------

def _parse_user_expr(answer: str) -> sp.Basic:
    t = _prep(answer).strip()
    if t.count("=") == 1 and "<" not in t and ">" not in t:
        left, right = t.split("=", 1)
        if re.fullmatch(r"\s*[A-Za-z]\s*'*\s*(\(\s*[A-Za-z]\s*\))?\s*|\s*d[A-Za-z]?\s*/\s*d[A-Za-z]\s*", left):
            t = right
    t = t.replace("≈", " ")
    try:
        return P.parse_math(P.normalize(t))
    except P.ParseError as exc:
        raise AnswerParseError(f"Could not read “{answer.strip()}”: {exc}") from exc


def _check_expr(ref: Reference, answer: str, tol: Optional[float]) -> CheckResult:
    if ref.kind == P.KIND_LIMIT:
        low = answer.strip().lower()
        if _DNE_RE.match(low):
            if ref.dne:
                return CheckResult(verdict=V_CORRECT, headline="✓ Correct: the limit does not exist.")
            return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct: the limit does exist.",
                               details=["Check whether the left-hand and right-hand limits agree."])
        if ref.dne:
            return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct.",
                               details=["Compare the limit from the left with the limit from the right."])
    user = _parse_user_expr(answer)
    decimals = _decimals_in(answer)
    r = ref.expr
    if not user.free_symbols and not r.free_symbols:
        m = _match(user, r, decimals, tol)
        if m == "exact":
            return CheckResult(verdict=V_CORRECT, headline="✓ Correct!")
        if m == "rounded":
            return CheckResult(
                verdict=V_CORRECT_ROUNDED, headline="✓ Correct (as a rounded decimal).",
                details=[f"Your value agrees with the exact answer to {decimals} decimal place(s). Check this is the rounding the question asks for."])
        details = []
        h = _hint_value(user, r)
        if h:
            details.append(h)
        if decimals and abs(complex(sp.N(user - r))) < 0.5 * 10 ** (-(decimals - 1)):
            details.append("Your answer is close. Check your rounding.")
        return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct.", details=details)
    if exprs_equivalent(user, r):
        return _form_feedback(ref, user)
    return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct.", details=_expr_hints(ref, user))


def _form_feedback(ref: Reference, user) -> CheckResult:
    kind = ref.kind
    r = ref.expr
    notes: list[str] = []
    if kind == P.KIND_FACTOR and user.is_Add and not r.is_Add:
        return CheckResult(verdict=V_PARTIAL, headline="The value is right, but it is not factorised.",
                           details=["Your expression equals the original, but the question asks for a product of factors."])
    if kind == P.KIND_EXPAND and sp.expand(user) != user:
        return CheckResult(verdict=V_PARTIAL, headline="The value is right, but it is not fully expanded.",
                           details=["Multiply out the remaining brackets and collect like terms."])
    if kind == P.KIND_SIMPLIFY and sp.count_ops(user) > sp.count_ops(r):
        notes.append("It can be simplified further.")
    if kind == P.KIND_DIFF and user.has(sp.Derivative):
        return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct.", details=["Your answer still contains a derivative; work it out."])
    return CheckResult(verdict=V_CORRECT, headline="✓ Correct!" + (" (equivalent form)" if pretty(user) != pretty(r) else ""), details=notes)


def _expr_hints(ref: Reference, user) -> list[str]:
    r = ref.expr
    hints: list[str] = []
    try:
        prob = ref.problem
        if ref.kind == P.KIND_DIFF and prob is not None and prob.expr is not None and prob.var is not None:
            x = prob.var
            expr = prob.expr
            if prob.order == 1:
                ratio2 = sp.simplify(r / user) if user != 0 else None
                for node in sp.preorder_traversal(expr):
                    inner = None
                    if isinstance(node, sp.Pow) and node.base.has(x) and node.base != x and not node.exp.has(x):
                        inner = node.base
                    elif isinstance(node, sp.Function) and len(node.args) == 1 and node.args[0].has(x) and node.args[0] != x:
                        inner = node.args[0]
                    if inner is not None and ratio2 is not None and sp.simplify(ratio2 - sp.diff(inner, x)) == 0:
                        hints.append(f"It looks like you forgot the chain rule: multiply by the derivative of the inside, d/d{x.name}[{pretty(inner)}] = {pretty(sp.diff(inner, x))}.")
                        break
                factors = [f for f in sp.Mul.make_args(expr) if f.has(x)]
                if len(factors) == 2:
                    naive = sp.diff(factors[0], x) * sp.diff(factors[1], x) * sp.Mul(*[f for f in sp.Mul.make_args(expr) if not f.has(x)])
                    if exprs_equivalent(user, naive):
                        hints.append("It looks like you multiplied the two derivatives. For a product, use the product rule: u′v + uv′.")
        if hints:
            return hints
        if exprs_equivalent(user, -r):
            hints.append("Your answer is the negative of the correct one, so look for a sign error.")
        else:
            ratio = sp.simplify(user / r) if r != 0 else None
            if ratio is not None and ratio.is_number and ratio.is_finite:
                hints.append(f"Your answer is {pretty(ratio)} times the correct one; check a constant factor.")
            else:
                diff = sp.simplify(user - r)
                if diff.is_number and diff != 0:
                    hints.append(f"Your answer differs from the correct one by the constant {pretty(diff)}; check a number you added or dropped.")
    except Exception:  # noqa: BLE001 - hints are best effort
        pass
    return hints


# --- antiderivative -------------------------------------------------------------------------------

def _check_antiderivative(ref: Reference, answer: str) -> CheckResult:
    x = ref.var
    integrand = ref.equation
    t = re.sub(r"\+\s*[Cc]\b", "", _prep(answer))
    had_c = bool(re.search(r"\+\s*[Cc]\b", answer))
    user = _parse_user_expr(t)
    if user.has(sp.Integral):
        return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct.", details=["Your answer still contains an integral."])
    try:
        d = sp.diff(user, x)
    except Exception:  # noqa: BLE001
        raise AnswerParseError("I couldn't differentiate your answer to check it.")
    if exprs_equivalent(d, integrand):
        notes = ["I checked by differentiating your answer: it gives back the integrand."]
        if not had_c:
            notes.append("Remember to write + C for an indefinite integral.")
        return CheckResult(verdict=V_CORRECT, headline="✓ Correct!", details=notes)
    details = [f"I differentiated your answer and got {pretty(sp.simplify(d))}, which is not the integrand {pretty(integrand)}."]
    try:
        ratio = sp.simplify(d / integrand)
        if ratio.is_number and ratio.is_finite and ratio != 0:
            details.append(f"Your derivative is {pretty(ratio)} times the integrand; check the constant factor (for substitution, divide by the derivative of the inside).")
    except Exception:  # noqa: BLE001
        pass
    return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct.", details=details)


# --- sets (inequalities) --------------------------------------------------------------------------

def _bound(text: str):
    try:
        return P.parse_math(P.normalize(text))
    except P.ParseError as exc:
        raise AnswerParseError(f"Could not read “{text.strip()}”: {exc}") from exc


def parse_user_set(text: str, var: sp.Symbol) -> sp.Set:
    raw = _prep(text)
    low = raw.strip().strip(".")
    if _NONE_RE.match(low):
        return sp.S.EmptySet
    if _ALL_RE.match(low):
        return sp.S.Reals
    t = raw.replace("≤", "<=").replace("≥", ">=").replace("−", "-").replace("∞", "oo")
    t = re.sub(r"\bx\s*(∈|in)\s*", "", t) if var.name == "x" else re.sub(rf"\b{var.name}\s*(∈|in)\s*", "", t)
    parts = [p for p in re.split(r"∪|\bU\b|\bor\b|\bu\b", t) if p.strip()]
    out = sp.S.EmptySet
    for part in parts:
        out = out.union(_parse_set_part(part.strip(), var))
    return out


def _parse_set_part(part: str, var: sp.Symbol) -> sp.Set:
    m = re.fullmatch(r"([\(\[])\s*(.+?)\s*,\s*(.+?)\s*([\)\]])", part)
    if m:
        a, b = _bound(m.group(2)), _bound(m.group(3))
        return sp.Interval(a, b, m.group(1) == "(", m.group(4) == ")")
    if part.startswith("{") and part.endswith("}"):
        return sp.FiniteSet(*[_bound(p) for p in P.split_top_level(part[1:-1], ",")])
    try:
        exprs, ops = P.split_relations(P.normalize(part))
    except P.ParseError as exc:
        raise AnswerParseError(f"Could not read “{part}”: {exc}") from exc
    if len(ops) == 2 and all(o in ("<", "<=", ">", ">=") for o in ops):
        a, mid, b = _bound(exprs[0]), P.parse_math(P.normalize(exprs[1])), _bound(exprs[2])
        if mid != var:
            raise AnswerParseError(f"In “{part}” the middle must be just {var.name}.")
        if ops[0].startswith("<") and ops[1].startswith("<"):
            return sp.Interval(a, b, ops[0] == "<", ops[1] == "<")
        if ops[0].startswith(">") and ops[1].startswith(">"):
            return sp.Interval(b, a, ops[1] == ">", ops[0] == ">")
        raise AnswerParseError(f"“{part}” mixes < and > in one chain.")
    if len(ops) == 1:
        lhs, rhs = P.parse_math(P.normalize(exprs[0])), P.parse_math(P.normalize(exprs[1]))
        op = ops[0]
        if op == "=":
            if lhs == var:
                return sp.FiniteSet(rhs)
            raise AnswerParseError(f"Could not read “{part}”.")
        if lhs != var and rhs == var:
            lhs, rhs = rhs, lhs
            op = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}[op]
        if lhs != var:
            raise AnswerParseError(f"Write the answer with {var.name} on its own side, e.g.  {var.name} > 3.")
        if op == "<":
            return sp.Interval.open(-sp.oo, rhs)
        if op == "<=":
            return sp.Interval(-sp.oo, rhs, True, False)
        if op == ">":
            return sp.Interval.open(rhs, sp.oo)
        if op == ">=":
            return sp.Interval(rhs, sp.oo, False, True)
    raise AnswerParseError(f"Could not read “{part}”.")


def _signature(s) -> Optional[list]:
    items = []
    parts = s.args if isinstance(s, sp.Union) else [s]
    for p in parts:
        if isinstance(p, sp.Interval):
            lo = -1e300 if p.start == -sp.oo else float(sp.N(p.start))
            hi = 1e300 if p.end == sp.oo else float(sp.N(p.end))
            items.append((lo, hi, bool(p.left_open), bool(p.right_open)))
        elif isinstance(p, sp.FiniteSet):
            for a in p.args:
                v = float(sp.N(a))
                items.append((v, v, False, False))
        elif p == sp.S.EmptySet:
            continue
        else:
            return None
    return sorted(items)


def _sig_equal(a: list, b: list, tol: float, flags: bool = True) -> bool:
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if abs(x[0] - y[0]) > tol * max(1.0, abs(y[0])) or abs(x[1] - y[1]) > tol * max(1.0, abs(y[1])):
            return False
        if flags and (x[2] != y[2] or x[3] != y[3]):
            return False
    return True


def _check_set(ref: Reference, answer: str, tol: Optional[float]) -> CheckResult:
    var = ref.var
    user = parse_user_set(answer, var)
    target = ref.solset
    decimals = _decimals_in(answer)
    if user == target:
        return CheckResult(verdict=V_CORRECT, headline="✓ Correct!")
    sa, sb = _signature(user), _signature(target)
    if sa is not None and sb is not None:
        if _sig_equal(sa, sb, 1e-9):
            return CheckResult(verdict=V_CORRECT, headline="✓ Correct!")
        if decimals and _sig_equal(sa, sb, 0.5 * 10 ** (-decimals) + 1e-9):
            return CheckResult(verdict=V_CORRECT_ROUNDED, headline="✓ Correct (decimal endpoints).")
        if tol and _sig_equal(sa, sb, tol):
            return CheckResult(verdict=V_CORRECT_ROUNDED, headline="✓ Correct within the tolerance.")
        if _sig_equal(sa, sb, 1e-9, flags=False):
            return CheckResult(
                verdict=V_PARTIAL, headline="Right endpoints, but check which ones are included.",
                details=["Use ≤ or ≥ (square bracket) only when the inequality allows equality; use < or > (round bracket) otherwise. Values that make a denominator 0 are never included."])
    details = []
    try:
        comp = sp.S.Reals - target
        sc = _signature(comp)
        if user == comp or (sa is not None and sc is not None and _sig_equal(sa, sc, 1e-9, flags=False)):
            details.append("Your answer points the wrong way (it is the opposite region). Check the direction of the inequality sign: it flips when you multiply or divide by a negative number.")
    except Exception:  # noqa: BLE001
        pass
    if user.is_subset(target) and user != target:
        details.append("Everything in your answer works, but you are missing part of the solution set.")
    elif target.is_subset(user) and user != target:
        details.append("Your answer includes values that do not satisfy the inequality.")
    return CheckResult(verdict=V_INCORRECT, headline="✗ Not correct.", details=details)
