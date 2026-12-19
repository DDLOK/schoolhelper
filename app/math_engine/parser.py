"""Turn the text of a school math problem into SymPy objects.

Nothing is guessed: if the text cannot be understood, ParseError is raised with a plain-English reason.

Security: problem text comes from a website, so it is never handed to SymPy's eval-based parser
until every character and every identifier has been whitelisted (see `_sanitize`).
"""

from __future__ import annotations

import builtins
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

# IB / most school syllabi: log(x) means base 10, ln(x) is natural. Set to False for natural-log `log`.
LOG_MEANS_BASE_10 = True

MAX_INPUT_CHARS = 600


class ParseError(Exception):
    pass


# --------------------------------------------------------------------------------------------------
# Names that may appear in math text
# --------------------------------------------------------------------------------------------------

def _log(x, base=None):
    if base is None:
        base = 10 if LOG_MEANS_BASE_10 else sp.E
    return sp.log(x, base)


def _root(x, n):
    return sp.root(x, n)


FUNCTION_TABLE: dict[str, Callable] = {
    "sin": sp.sin, "cos": sp.cos, "tan": sp.tan, "cot": sp.cot, "sec": sp.sec, "csc": sp.csc,
    "asin": sp.asin, "acos": sp.acos, "atan": sp.atan,
    "arcsin": sp.asin, "arccos": sp.acos, "arctan": sp.atan,
    "sinh": sp.sinh, "cosh": sp.cosh, "tanh": sp.tanh,
    "sqrt": sp.sqrt, "cbrt": sp.cbrt, "root": _root,
    "exp": sp.exp, "ln": sp.log, "log": _log, "abs": sp.Abs,
    "floor": sp.floor, "ceiling": sp.ceiling,
}
CONSTANT_NAMES = {"pi", "oo", "inf", "infinity"}
KNOWN_WORDS = set(FUNCTION_TABLE) | CONSTANT_NAMES | {"theta", "alpha", "beta", "gamma", "delta", "phi", "omega", "sigma", "mu"}

# English words that must never be read as a product of variables.
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "do", "for", "from", "give", "has", "have", "how", "if",
    "in", "is", "it", "its", "me", "no", "of", "on", "or", "our", "so", "that", "the", "then", "to", "up",
    "us", "we", "what", "when", "where", "which", "with", "you", "your", "all", "any", "can", "does", "each",
    "find", "get", "let", "not", "now", "one", "two", "use", "using", "value", "values", "was", "will", "x-axis",
    "solve", "simplify", "expand", "factor", "evaluate", "calculate", "compute", "differentiate", "integrate",
}
VARIABLE_LETTERS = set("abcdfghkmnpqrstuvwxyz")  # letters that can plausibly form products like "xy"

_BUILTIN_NAMES = set(dir(builtins))


def _locals() -> dict[str, Any]:
    d: dict[str, Any] = {}
    for c in "abcdefghijklmnopqrstuvwxyz":
        d[c] = sp.Symbol(c)
    for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        d[c] = sp.Symbol(c)
    d["e"] = sp.E
    d["pi"] = sp.pi
    d["oo"] = sp.oo
    d["inf"] = sp.oo
    d["infinity"] = sp.oo
    for g in ("theta", "alpha", "beta", "gamma", "delta", "phi", "omega", "sigma", "mu"):
        d[g] = sp.Symbol(g)
    d.update(FUNCTION_TABLE)
    return d


_TRANSFORMS = standard_transformations + (convert_xor, implicit_multiplication_application)

_ALLOWED_CHARS = re.compile(r"^[A-Za-z0-9\s+\-*/^().,=<>!|%]*$")
_IDENT = re.compile(r"[A-Za-z]+")


def _sanitize(s: str) -> str:
    if len(s) > MAX_INPUT_CHARS:
        raise ParseError("The problem text is too long to read safely.")
    if not _ALLOWED_CHARS.match(s):
        bad = sorted({c for c in s if not re.match(r"[A-Za-z0-9\s+\-*/^().,=<>!|%]", c)})
        raise ParseError("Unsupported character(s) in the math: " + " ".join(bad[:6]))
    if re.search(r"\.[A-Za-z]", s):
        raise ParseError("Unsupported notation (a '.' followed by a letter).")
    for m in _IDENT.finditer(s):
        word = m.group(0)
        low = word.lower()
        following = s[m.end():].lstrip()
        is_call = following.startswith("(")
        if low in FUNCTION_TABLE:
            continue
        if low in CONSTANT_NAMES or low in KNOWN_WORDS:
            continue
        if len(word) == 1:
            continue
        if low in _BUILTIN_NAMES or low in STOPWORDS:
            raise ParseError(f"Unexpected word in the math: {word!r}")
        if is_call:
            raise ParseError(f"Unknown function: {word}(...)")
        if len(word) > 4 or not all(ch.lower() in VARIABLE_LETTERS | {"e"} for ch in word):
            raise ParseError(f"Unexpected word in the math: {word!r}")
    return s


def parse_math(s: str) -> sp.Basic:
    """Parse one math expression (not an equation)."""
    s = s.strip()
    if not s:
        raise ParseError("Nothing to parse.")
    s = _sanitize(s)
    if "=" in s or "<" in s or ">" in s:
        raise ParseError("Expected an expression, found a relation.")
    s = s.replace("|", "")  # |x| is converted to abs(x) earlier in normalize()
    try:
        value = parse_expr(s, local_dict=_locals(), transformations=_TRANSFORMS, evaluate=True)
    except Exception as exc:  # noqa: BLE001 - SyntaxError, TokenError, TypeError, ...
        raise ParseError(f"Could not read the math: {s!r} ({type(exc).__name__}).") from exc
    if not isinstance(value, sp.Basic):
        raise ParseError(f"Could not read the math: {s!r}.")
    if isinstance(value, (sp.Tuple, sp.Dict)):
        raise ParseError(f"Could not read the math: {s!r}.")
    return value


def parse_unevaluated(s: str) -> sp.Basic:
    """Parse without evaluating, so arithmetic can be shown step by step."""
    s = _sanitize(s.strip())
    try:
        value = parse_expr(s, local_dict=_locals(), transformations=_TRANSFORMS, evaluate=False)
    except Exception as exc:  # noqa: BLE001
        raise ParseError(f"Could not read the math: {s!r}.") from exc
    if not isinstance(value, sp.Basic):
        raise ParseError(f"Could not read the math: {s!r}.")
    return value


# --------------------------------------------------------------------------------------------------
# Normalising text: unicode, LaTeX, degrees, percent
# --------------------------------------------------------------------------------------------------

_SUPER_MAP = {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "⁻": "-", "⁺": "+"}
_VULGAR = {"½": "(1/2)", "⅓": "(1/3)", "⅔": "(2/3)", "¼": "(1/4)", "¾": "(3/4)", "⅕": "(1/5)", "⅛": "(1/8)"}
_UNICODE_MAP = {
    "×": "*", "·": "*", "⋅": "*", "∙": "*", "÷": "/", "−": "-", "–": "-", "—": "-", "‒": "-",
    "π": "pi", "∞": "oo", "≤": "<=", "≥": ">=", "≠": "!=", "⩽": "<=", "⩾": ">=",
    "→": "->", "⟶": "->", "θ": "theta", "α": "alpha", "β": "beta", "φ": "phi", "ω": "omega",
    "“": '"', "”": '"', "’": "'", "‘": "'", "\u00a0": " ", "\u2009": " ", "\u200b": "",
}


def _take_group(s: str, i: int) -> tuple[str, int]:
    """s[i] must be '{'. Returns (inner, index after the matching '}')."""
    depth = 0
    for j in range(i, len(s)):
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
    raise ParseError("Unbalanced braces in LaTeX.")


def latex_to_plain(s: str) -> str:
    if "\\" not in s and "$" not in s:
        return s
    s = s.replace("$", " ")
    s = re.sub(r"\\[,;:! ]", " ", s)
    s = s.replace("\\left", "").replace("\\right", "")
    s = s.replace("\\(", " ").replace("\\)", " ").replace("\\[", " ").replace("\\]", " ")
    for _ in range(12):  # nested \frac / \sqrt
        m = re.search(r"\\(d?frac)\s*\{", s)
        if m:
            num, j = _take_group(s, m.end() - 1)
            if j >= len(s) or s[j] != "{":
                raise ParseError("Malformed \\frac in LaTeX.")
            den, k = _take_group(s, j)
            s = s[:m.start()] + f"(({num})/({den}))" + s[k:]
            continue
        m = re.search(r"\\sqrt\s*(\[([^\]]*)\])?\s*\{", s)
        if m:
            inner, j = _take_group(s, m.end() - 1)
            rep = f"root({inner},{m.group(2)})" if m.group(2) else f"sqrt({inner})"
            s = s[:m.start()] + rep + s[j:]
            continue
        break
    s = re.sub(r"lim\s*_\s*\{([^}]*)\}", r" lim \1 ", s.replace("\\lim", "lim"))
    s = re.sub(r"(int|∫)\s*_\s*\{([^}]*)\}\s*\^\s*\{([^}]*)\}", r"∫_\2^\3 ", s.replace("\\int", "∫"))
    s = s.replace("\\int", "∫")
    s = re.sub(r"log\s*_\s*\{([^}]*)\}", r"log_\1", s.replace("\\log", "log"))
    s = re.sub(r"\^\s*\{([^}]*)\}", r"^(\1)", s)
    repl = {
        "\\cdot": "*", "\\times": "*", "\\div": "/", "\\pi": "pi", "\\infty": "oo", "\\ln": "ln",
        "\\sin": "sin", "\\cos": "cos", "\\tan": "tan", "\\sec": "sec", "\\csc": "csc", "\\cot": "cot",
        "\\arcsin": "arcsin", "\\arccos": "arccos", "\\arctan": "arctan", "\\exp": "exp",
        "\\leq": "<=", "\\le": "<=", "\\geq": ">=", "\\ge": ">=", "\\neq": "!=", "\\ne": "!=",
        "\\to": "->", "\\rightarrow": "->", "\\theta": "theta", "\\alpha": "alpha", "\\beta": "beta",
        "\\circ": "°", "\\degree": "°", "\\cup": "∪",
    }
    for k in sorted(repl, key=len, reverse=True):
        s = s.replace(k, repl[k])
    s = s.replace("{", "(").replace("}", ")")
    if "\\" in s:
        cmd = re.search(r"\\[A-Za-z]+", s)
        raise ParseError("Unsupported LaTeX command: " + (cmd.group(0) if cmd else "\\"))
    return s


def normalize(text: str) -> str:
    """Make the text uniform: ASCII operators, no LaTeX, degrees -> radians, % -> /100."""
    s = text.strip()
    s = latex_to_plain(s)
    for k, v in _VULGAR.items():
        s = s.replace(k, v)
    # superscripts: x² x⁻¹ -> x^(2) x^(-1)
    s = re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]+", lambda m: "^(" + "".join(_SUPER_MAP[c] for c in m.group(0)) + ")", s)
    for k, v in _UNICODE_MAP.items():
        s = s.replace(k, v)
    # roots: √(…) √x √2 ∛x
    s = re.sub(r"∛\s*\(", "cbrt(", s)
    s = re.sub(r"∛\s*([A-Za-z0-9.]+)", r"cbrt(\1)", s)
    s = re.sub(r"√\s*\(", "sqrt(", s)
    s = re.sub(r"√\s*([A-Za-z0-9.]+)", r"sqrt(\1)", s)
    # |x| -> abs(x) (non-nested only)
    s = re.sub(r"\|([^|]+)\|", r"abs(\1)", s)
    # log_2(x) / log_2 x  -> log(x,2)
    s = re.sub(r"log_\(?(\d+(?:\.\d+)?|[a-z])\)?\s*\(([^()]*)\)", r"log(\2,\1)", s)
    s = re.sub(r"log_\(?(\d+(?:\.\d+)?|[a-z])\)?\s*([A-Za-z0-9.^]+)", r"log(\2,\1)", s)
    # degrees
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(?:°|degrees?\b|deg\b)", r"(\1*pi/180)", s)
    s = s.replace("°", "")
    # percent: "15% of 80" -> "(15/100)*80", "15%" -> "(15/100)"
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\s*", r"(\1/100)*", s, flags=re.I)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", s)
    s = s.replace("’", "'")
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    return s.strip()


# --------------------------------------------------------------------------------------------------
# Relations
# --------------------------------------------------------------------------------------------------

_REL_SPLIT = re.compile(r"(<=|>=|!=|==|<|>|=)")


def split_relations(frag: str) -> tuple[list[str], list[str]]:
    """'a < x <= b' -> (['a','x','b'], ['<','<=']). Raises ParseError when there is no relation."""
    parts = _REL_SPLIT.split(frag)
    exprs = [p.strip() for p in parts[0::2]]
    ops = [("=" if p == "==" else p) for p in parts[1::2]]
    if not ops:
        raise ParseError("No equals sign or inequality sign found.")
    if any(not e for e in exprs):
        raise ParseError("A side of the equation is empty.")
    return exprs, ops


def split_top_level(s: str, seps: str = ",;") -> list[str]:
    out, depth, cur = [], 0, []
    for ch in s:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch in seps and depth == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return [p.strip() for p in out if p.strip()]


def parse_equation(piece: str) -> sp.Eq:
    exprs, ops = split_relations(piece)
    if ops != ["="] or len(exprs) != 2:
        raise ParseError("Expected a single equation 'left = right'.")
    return sp.Eq(parse_math(exprs[0]), parse_math(exprs[1]), evaluate=False)


def parse_equations(frag: str) -> list[sp.Eq]:
    pieces = split_top_level(frag.replace(" and ", ","))
    eqs = [parse_equation(p) for p in pieces]
    if not eqs:
        raise ParseError("No equation found.")
    return eqs


_OP_FUNCS = {"<": sp.Lt, ">": sp.Gt, "<=": sp.Le, ">=": sp.Ge}


def parse_inequality(frag: str) -> tuple[sp.Basic, str]:
    """Returns (relational, op). Chained forms a<x<b are returned as an And of two relations."""
    exprs, ops = split_relations(frag)
    if any(o in ("=", "!=") for o in ops):
        raise ParseError("Expected an inequality (<, >, ≤, ≥).")
    vals = [parse_math(e) for e in exprs]
    rels = [_OP_FUNCS[o](vals[i], vals[i + 1], evaluate=False) for i, o in enumerate(ops)]
    if len(rels) == 1:
        return rels[0], ops[0]
    return sp.And(*rels), "chain"


# --------------------------------------------------------------------------------------------------
# Problem model
# --------------------------------------------------------------------------------------------------

KIND_SOLVE = "solve"
KIND_INEQUALITY = "inequality"
KIND_SIMPLIFY = "simplify"
KIND_EXPAND = "expand"
KIND_FACTOR = "factor"
KIND_DIFF = "diff"
KIND_INTEGRAL = "integral"
KIND_LIMIT = "limit"
KIND_EVALUATE = "evaluate"


@dataclass
class ParsedProblem:
    kind: str
    source: str
    expr: Optional[sp.Basic] = None
    equations: list = field(default_factory=list)
    relation: Optional[sp.Basic] = None
    unknowns: list = field(default_factory=list)
    var: Optional[sp.Symbol] = None
    lower: Optional[sp.Basic] = None
    upper: Optional[sp.Basic] = None
    order: int = 1
    point: Optional[sp.Basic] = None
    direction: str = ""
    domain: Optional[tuple] = None
    degrees: bool = False
    echo: str = ""
    fragment: str = ""


_RE_LIMIT = re.compile(r"\blim\b|\blimit\b", re.I)
_RE_INTEGRAL = re.compile(r"integra(?:l|te|tion)|∫|antiderivative|\bint\b", re.I)
_RE_DIFF = re.compile(r"differentiat|derivative|\bd\s*/\s*d[a-z]\b|\bd[a-z]\s*/\s*d[a-z]\b|\b[a-z]'+\s*\(|\b[a-z]'+", re.I)
_RE_FACTOR = re.compile(r"\bfactori[sz]e\b|\bfactor\b|\bfactorisation\b|\bfactorization\b", re.I)
_RE_EXPAND = re.compile(r"\bexpand\b|\bmultiply out\b", re.I)
_RE_SIMPLIFY = re.compile(r"\bsimplify\b|\bsimplified\b|\breduce\b", re.I)
_RE_SOLVE = re.compile(
    r"\bsolve\b|\bfind\s+(?:all\s+)?(?:the\s+)?(?:real\s+)?(?:values?|solutions?|roots?|zeros?|zeroes)\b|\broots?\b|\bzeros?\b"
    r"|\bfind\s+[a-z]\b|\bdetermine\s+[a-z]\b|\bwhat\s+is\s+[a-z]\b",
    re.I,
)
_RE_EVAL = re.compile(r"\bevaluate\b|\bcalculate\b|\bcompute\b|\bwork\s+out\b|\bwhat\s+is\b|\bfind\s+the\s+value\b", re.I)

_LEADING_NUMBER = re.compile(r"^\s*(?:q(?:uestion)?\s*)?\(?\d{1,3}[\.\):]\s+", re.I)


def _is_word(tok: str) -> bool:
    core = re.sub(r"^[^A-Za-z]+|[^A-Za-z]+$", "", tok)
    if not core or not core.isalpha():
        return False
    low = core.lower()
    if low in KNOWN_WORDS:
        return False
    if len(core) == 1:
        return False
    # a token like "x^2" or "2x" has non-letters in the middle, so it is not a plain word
    if re.fullmatch(r"[A-Za-z]+", re.sub(r"^[^A-Za-z]+|[^A-Za-z]+$", "", tok)) is None:
        return False
    if low in STOPWORDS:
        return True
    if all(c in VARIABLE_LETTERS for c in low) and len(low) <= 3:
        return False  # "xy", "ab": products of variables
    return True


def find_fragment(text: str, validator: Callable[[str], Any], prefer_equation: bool = False) -> tuple[str, Any]:
    """Find the longest run of tokens that is valid math. Returns (fragment, validator result)."""
    text = _LEADING_NUMBER.sub("", text)
    tokens = text.split()
    if len(tokens) > 80:
        raise ParseError("The problem text is too long to find the math in it.")
    n = len(tokens)
    word = [_is_word(t) for t in tokens]
    last_error: Optional[ParseError] = None
    for length in range(n, 0, -1):
        for i in range(0, n - length + 1):
            if any(word[i:i + length]):
                continue
            frag = " ".join(tokens[i:i + length]).strip(" .,;:?!")
            if not frag:
                continue
            try:
                return frag, validator(frag)
            except ParseError as exc:
                last_error = exc
            except Exception as exc:  # noqa: BLE001 - never let a parser quirk escape
                last_error = ParseError(str(exc))
    raise last_error or ParseError("I could not find any math in the text.")


def _free_symbols(*objs) -> list[sp.Symbol]:
    syms: set[sp.Symbol] = set()
    for o in objs:
        syms |= {s for s in o.free_symbols if isinstance(s, sp.Symbol)}
    return sorted(syms, key=lambda s: s.name)


def _pick_variable(text: str, free: list[sp.Symbol], hint: Optional[str] = None) -> Optional[sp.Symbol]:
    if hint:
        return sp.Symbol(hint)
    m = re.search(r"\b(?:for|with respect to|w\.r\.t\.?|wrt)\s+([a-z])\b", text, re.I)
    if m:
        return sp.Symbol(m.group(1).lower())
    if len(free) == 1:
        return free[0]
    for pref in ("x", "t", "y", "n", "z"):
        sym = sp.Symbol(pref)
        if sym in free:
            return sym
    return free[0] if free else None


def detect_kind(t: str) -> str:
    has_cmp = bool(re.search(r"<=|>=|(?<![<>=!])[<>](?!=)", t))
    if _RE_LIMIT.search(t) or re.search(r"->|\bapproaches\b|\btends to\b", t) and _RE_LIMIT.search(t):
        return KIND_LIMIT
    if _RE_INTEGRAL.search(t):
        return KIND_INTEGRAL
    if _RE_DIFF.search(t):
        return KIND_DIFF
    if _RE_FACTOR.search(t):
        return KIND_FACTOR
    if _RE_EXPAND.search(t):
        return KIND_EXPAND
    if _RE_SIMPLIFY.search(t):
        return KIND_SIMPLIFY
    has_eq = bool(re.search(r"(?<![<>=!])=(?!=)", t))
    if has_cmp and not (has_eq and _DOMAIN_RE.search(t)):
        return KIND_INEQUALITY
    if has_eq:
        return KIND_SOLVE
    if _RE_SOLVE.search(t):
        return KIND_SOLVE
    if _RE_EVAL.search(t):
        return KIND_EVALUATE
    return ""


def _parse_point(tok: str) -> sp.Basic:
    tok = tok.strip().replace(" ", "")
    return parse_math(normalize(tok))


def _echo_expr(e) -> str:
    from app.math_engine.fmt import pretty
    return pretty(e)


def echo_text(frag: str) -> str:
    """The fragment as the user wrote it, tidied for display (not re-evaluated)."""
    s = frag.strip()
    s = re.sub(r"log\(([^(),]+),\s*(\d+|[a-z])\)", r"log_\2(\1)", s)
    s = s.replace("<=", "≤").replace(">=", "≥").replace("!=", "≠").replace("->", "→")
    s = re.sub(r"\bpi\b", "π", s)
    s = re.sub(r"\boo\b", "∞", s)
    s = s.replace("sqrt(", "√(").replace("**", "^")
    s = re.sub(r"(?<=\S)\s*\*\s*(?=\S)", "·", s)
    return s


def parse_problem(text: str) -> ParsedProblem:
    if not text or not text.strip():
        raise ParseError("The problem text is empty.")
    t = normalize(text)
    degrees = bool(re.search(r"°|degrees?\b|\bdeg\b", text, re.I))
    kind = detect_kind(t)
    p: ParsedProblem
    if kind == KIND_LIMIT:
        p = _parse_limit(t)
    elif kind == KIND_INTEGRAL:
        p = _parse_integral(t)
    elif kind == KIND_DIFF:
        p = _parse_diff(t)
    elif kind in (KIND_FACTOR, KIND_EXPAND, KIND_SIMPLIFY):
        p = _parse_expr_task(t, kind)
    elif kind == KIND_INEQUALITY:
        p = _parse_inequality_task(t)
    elif kind == KIND_SOLVE:
        p = _parse_solve(t)
    elif kind == KIND_EVALUATE:
        p = _parse_evaluate(t)
    else:
        # No instruction word. A bare expression is evaluated (numbers only) or simplified.
        try:
            frag, expr = find_fragment(t, parse_math)
        except ParseError as exc:
            raise ParseError(
                "I could not tell what to do with this problem (no 'solve', 'simplify', 'differentiate', ... "
                "and no equation found). " + str(exc)
            ) from exc
        if len(frag) < 3 or not re.search(r"[\d+\-*/^=()]", frag):
            raise ParseError("I could not find an equation or expression in the text.")
        free = _free_symbols(expr)
        p = ParsedProblem(KIND_EVALUATE if not free else KIND_SIMPLIFY, t, expr=expr, echo=echo_text(frag), fragment=frag)
    p.source = t
    p.degrees = degrees
    return p


def _parse_expr_task(t: str, kind: str) -> ParsedProblem:
    frag, expr = find_fragment(t, parse_math)
    free = _free_symbols(expr)
    var = _pick_variable(t, free)
    verbs = {KIND_FACTOR: "Factorise", KIND_EXPAND: "Expand", KIND_SIMPLIFY: "Simplify"}
    return ParsedProblem(kind, t, expr=expr, var=var, unknowns=free, echo=f"{verbs[kind]} {echo_text(frag)}", fragment=frag)


def _parse_evaluate(t: str) -> ParsedProblem:
    frag, expr = find_fragment(t, parse_math)
    free = _free_symbols(expr)
    kind = KIND_EVALUATE if not free else KIND_SIMPLIFY
    return ParsedProblem(kind, t, expr=expr, unknowns=free, echo=f"Evaluate {echo_text(frag)}", fragment=frag)


_DOMAIN_RE = re.compile(
    r"(?P<a>[-+]?[\w.*/^()]+?)\s*(?P<o1><=|<)\s*(?P<v>[a-z])\s*(?P<o2><=|<)\s*(?P<b>[-+]?[\w.*/^()]+)", re.I
)


def _parse_solve(t: str) -> ParsedProblem:
    domain = None
    work = t
    m = _DOMAIN_RE.search(work)
    if m:
        rest = (work[:m.start()] + " " + work[m.end():])
        if re.search(r"(?<![<>=!])=(?!=)", rest):
            try:
                a = parse_math(m.group("a"))
                b = parse_math(m.group("b"))
                domain = (a, b, m.group("o1") == "<", m.group("o2") == "<", sp.Symbol(m.group("v").lower()))
                work = rest
            except ParseError:
                domain = None
    if len(re.findall(r"(?<![<>=!])=(?!=)", work)) >= 2:
        work = re.sub(r"\s+(?:and|&)\s+", ", ", work, flags=re.I)
    frag, eqs = find_fragment(work, parse_equations)
    free = _free_symbols(*[e.lhs for e in eqs], *[e.rhs for e in eqs])
    if not free:
        raise ParseError("This equation has no unknown to solve for.")
    if len(eqs) == 1:
        var = _pick_variable(work, free)
        unknowns = [var]
    else:
        unknowns = free
        var = free[0]
        if len(eqs) < len(free):
            raise ParseError(
                f"There are {len(eqs)} equations but {len(free)} unknowns ({', '.join(s.name for s in free)}); "
                "this is not enough information to find a single answer."
            )
    echo = "Solve " + echo_text(frag)
    if len(eqs) == 1 and len(free) > 1:
        echo += f"  for {var.name}"
    p = ParsedProblem(KIND_SOLVE, t, equations=eqs, unknowns=unknowns, var=var, echo=echo)
    if domain:
        p.domain = domain
        lo, hi, lo_open, hi_open, _ = domain
        p.echo += f"   for {echo_text(_echo_expr(lo))} {'<' if lo_open else '≤'} {var.name} {'<' if hi_open else '≤'} {echo_text(_echo_expr(hi))}"
    return p


def _parse_inequality_task(t: str) -> ParsedProblem:
    frag, (rel, op) = find_fragment(t, parse_inequality)
    free = _free_symbols(rel)
    if not free:
        raise ParseError("This inequality has no unknown.")
    var = _pick_variable(t, free)
    return ParsedProblem(KIND_INEQUALITY, t, relation=rel, unknowns=[var], var=var, echo="Solve " + echo_text(frag))


def _echo_inequality(frag: str) -> str:
    return frag.replace("<=", "≤").replace(">=", "≥").replace("*", "·").replace("**", "^")


def _strip_function_def(frag: str) -> str:
    """'f(x) = x^2' or 'y = x^2' -> 'x^2'."""
    if "=" in frag and "<" not in frag and ">" not in frag:
        left, right = frag.split("=", 1)
        if re.fullmatch(r"\s*[A-Za-z]\s*(\(\s*[A-Za-z]\s*\))?\s*", left):
            return right.strip()
    return frag


def _validate_expr_or_def(frag: str):
    return parse_math(_strip_function_def(frag))


def _parse_diff(t: str) -> ParsedProblem:
    work = t
    order = 1
    if re.search(r"\bsecond\b|\b[a-z]''", work, re.I):
        order = 2
    elif re.search(r"\bthird\b|\b[a-z]'''", work, re.I):
        order = 3
    m_order = re.search(r"d\^\(?(\d)\)?\s*[a-z]?\s*/\s*d[a-z]\^\(?(\d)\)?", work)
    if m_order:
        order = int(m_order.group(1))
    hint = None
    m = re.search(r"\bd[a-z]?\s*/\s*d([a-z])\b", work)
    if m:
        hint = m.group(1)
    point = None
    m = re.search(r"\b(?:at|when|where)\s+(?:the\s+point\s+)?([a-z])\s*=\s*([-+]?[\w./^()*]+)", work, re.I)
    if m:
        try:
            point = _parse_point(m.group(2))
            hint = hint or m.group(1).lower()
            work = work[:m.start()] + " " + work[m.end():]
        except ParseError:
            point = None
    m = re.search(r"\b(?:with respect to|wrt|w\.r\.t\.?)\s+([a-z])\b", work, re.I)
    if m:
        hint = m.group(1).lower()
    # drop derivative notation so only the function remains
    work = re.sub(r"\bd\^?\(?\d?\)?[a-z]?\s*/\s*d[a-z]\^?\(?\d?\)?", " ", work)
    work = re.sub(r"\b[a-z]'+\s*\(\s*[a-z0-9.]*\s*\)", " ", work)
    frag, expr = find_fragment(work, _validate_expr_or_def)
    free = _free_symbols(expr)
    var = _pick_variable(work, free, hint)
    if var is None:
        var = sp.Symbol("x")
    echo = f"Differentiate {echo_text(frag)} with respect to {var.name}"
    if order > 1:
        echo = f"Find the {'second' if order == 2 else 'third'} derivative of {echo_text(frag)} with respect to {var.name}"
    if point is not None:
        echo += f", then evaluate at {var.name} = {echo_text(_echo_expr(point))}"
    return ParsedProblem(KIND_DIFF, t, expr=expr, var=var, order=order, point=point, unknowns=free, echo=echo)


_BOUNDS_FROM_TO = re.compile(r"\bfrom\s+(?:[a-z]\s*=\s*)?(\S+)\s+to\s+(?:[a-z]\s*=\s*)?(\S+)", re.I)
_BOUNDS_BETWEEN = re.compile(r"\bbetween\s+(?:[a-z]\s*=\s*)?(\S+)\s+and\s+(?:[a-z]\s*=\s*)?(\S+)", re.I)
_BOUNDS_SYMBOL = re.compile(r"∫\s*_?\s*\(?([^\s^()]+)\)?\s*\^\s*\(?([^\s()]+)\)?")
_DIFFERENTIAL = re.compile(r"^(.*?[\w\)])\s*\bd([a-z])\s*$|^(.*?[\w\)])\s*d([a-z])\s*$", re.I)


def _parse_integral(t: str) -> ParsedProblem:
    work = t
    lower = upper = None
    m = _BOUNDS_SYMBOL.search(work)
    if m:
        try:
            lower, upper = _parse_point(m.group(1)), _parse_point(m.group(2))
            work = work[:m.start()] + " " + work[m.end():]
        except ParseError:
            lower = upper = None
    if lower is None:
        for rx in (_BOUNDS_FROM_TO, _BOUNDS_BETWEEN):
            m = rx.search(work)
            if m:
                try:
                    lower, upper = _parse_point(m.group(1).strip(",;:"), ), _parse_point(m.group(2).strip(",;:"))
                    work = work[:m.start()] + " " + work[m.end():]
                    break
                except ParseError:
                    lower = upper = None
    work = work.replace("∫", " ")
    hint = None

    def validate(frag: str):
        nonlocal hint
        frag = _strip_function_def(frag)
        dm = _DIFFERENTIAL.match(frag)
        var_hint = None
        if dm:
            body = dm.group(1) or dm.group(3)
            var_hint = (dm.group(2) or dm.group(4)).lower()
            try:
                expr = parse_math(body)
                hint = var_hint
                return expr
            except ParseError:
                pass
        expr = parse_math(frag)
        return expr

    frag, expr = find_fragment(work, validate)
    free = _free_symbols(expr)
    var = _pick_variable(work, free, hint)
    if var is None:
        var = sp.Symbol("x")
    if (lower is None) != (upper is None):
        raise ParseError("Only one bound of the integral was found.")
    if lower is None:
        echo = f"Integrate {echo_text(frag)}" if re.search(r"\bd[a-z]\s*$", frag) else f"Integrate {echo_text(frag)} d{var.name}"
    else:
        echo = f"Evaluate the definite integral of {echo_text(frag)}{'' if re.search(r'd[a-z]\s*$', frag) else ' d' + var.name} from {var.name} = {echo_text(_echo_expr(lower))} to {echo_text(_echo_expr(upper))}"
    return ParsedProblem(KIND_INTEGRAL, t, expr=expr, var=var, lower=lower, upper=upper, unknowns=free, echo=echo)


_LIMIT_POINT = re.compile(
    r"\b([a-z])\s*(?:->|approaches|tends\s+to|goes\s+to)\s*(?:the\s+value\s+)?"
    r"([-+]?\s*[\w./*^()]+?)\s*(\^?\s*[+-])?(?=\s|$|[,;)])",
    re.I,
)


def _parse_limit(t: str) -> ParsedProblem:
    m = _LIMIT_POINT.search(t)
    if not m:
        raise ParseError("I found a limit but not where the variable is heading (expected 'x -> a').")
    var = sp.Symbol(m.group(1).lower())
    point_text = m.group(2)
    suffix = (m.group(3) or "").replace("^", "").replace(" ", "")
    point_text = point_text.strip()
    direction = ""
    if suffix in ("+", "-"):
        direction = suffix
    elif point_text.endswith("+") or point_text.endswith("-"):
        direction, point_text = point_text[-1], point_text[:-1]
    point = _parse_point(point_text)
    work = t[:m.start()] + " " + t[m.end():]
    work = re.sub(r"\b(?:lim|limit)\b(?:\s+of)?", " ", work, flags=re.I)
    work = re.sub(r"\bas\b", " ", work, flags=re.I)
    frag, expr = find_fragment(work, parse_math)
    free = _free_symbols(expr)
    arrow = f"{var.name} → {_echo_expr(point)}{direction}"
    return ParsedProblem(
        KIND_LIMIT, t, expr=expr, var=var, point=point, direction=direction, unknowns=free,
        echo=f"Find lim ({arrow}) of {echo_text(frag)}",
    )
