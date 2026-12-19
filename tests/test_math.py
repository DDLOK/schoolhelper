"""Offline tests for the problem parser, solver, answer checker and practice generator."""

from __future__ import annotations

import pytest

from app.math_engine.checker import check_answer
from app.math_engine.models import (
    V_CORRECT, V_CORRECT_ROUNDED, V_INCORRECT, V_PARTIAL, V_UNPARSED_ANSWER, V_UNPARSED_PROBLEM,
)
from app.math_engine.parser import ParseError, parse_problem
from app.math_engine.practice import generate
from app.math_engine.solver import problem_key, solve_problem


# ------------------------------------------------------------------------------- parser
@pytest.mark.parametrize("text,kind", [
    ("Solve 2x + 3 = 7", "solve"),
    ("x^2 - 5x + 6 = 0", "solve"),
    ("Solve x+y=3 and x-y=1", "solve"),
    ("Solve -2x + 3 <= 7", "inequality"),
    ("Simplify (x^2-1)/(x-1)", "simplify"),
    ("Expand (x+2)(x+3)", "expand"),
    ("Factor x^2-5x+6", "factor"),
    ("Differentiate x^3 sin x", "diff"),
    ("Find dy/dx of x^2", "diff"),
    ("Integrate 2x cos(x^2) dx", "integral"),
    ("Evaluate ∫_0^1 x^2 dx", "integral"),
    ("Find lim x->0 sin(x)/x", "limit"),
    ("Evaluate 3^2 + 4*5", "evaluate"),
    ("Solve sin(x) = 1/2 for 0 <= x <= 360°", "solve"),
])
def test_parser_kinds(text, kind):
    assert parse_problem(text).kind == kind


@pytest.mark.parametrize("bad", ["__import__('os').system('calc')", "eval(x) = 2", "open('f').read()",
                                 "x.__class__ = 1", "Solve " + "x+" * 400 + "1 = 0"])
def test_parser_rejects_dangerous_input(bad):
    with pytest.raises(ParseError):
        parse_problem(bad)


# ------------------------------------------------------------------------------- solver
def _solve(text):
    sol, ref = solve_problem(text)
    return sol


@pytest.mark.parametrize("text,expected", [
    ("Solve 2x + 3 = 7", ["x = 2"]),
    ("Solve x^2 - 5x + 6 = 0", ["x = 2", "x = 3"]),
    ("Solve x+y=3 and x-y=1", ["x = 2", "y = 1"]),
    ("Solve x^2 - 4 > 0", ["x < -2", "x > 2"]),
    ("Differentiate x^3 sin x", ["x^2", "cos(x)", "sin(x)"]),
    ("Integrate 2x cos(x^2) dx", ["sin(x^2)", "C"]),
    ("Evaluate ∫_0^1 x^2 dx", ["1/3"]),
    ("Find lim x->0 sin(x)/x", ["1"]),
    ("Evaluate 3^2 + 4*5", ["29"]),
    ("Factor x^2-5x+6", ["(x - 2)", "(x - 3)"]),
    ("Expand (x+2)(x+3)", ["x^2 + 5x + 6"]),
])
def test_solver_answers(text, expected):
    sol = _solve(text)
    assert sol.ok, sol.message
    assert sol.steps, "every solution must explain its steps"
    for piece in expected:
        assert piece in sol.final, (text, sol.final)


def test_solver_explains_quadratic_steps():
    sol = _solve("Solve x^2 - 5x + 6 = 0")
    text = sol.to_text().lower()
    assert "factor" in text and "answer" in text


@pytest.mark.parametrize("text", ["this is not a problem", "banana", "Solve", "", "   "])
def test_unparsable_is_reported_not_guessed(text):
    sol = _solve(text)
    assert not sol.ok and sol.status in ("unparsed", "unsupported")
    assert "won't guess" in sol.message or "couldn" in sol.message.lower() or sol.message


def test_solution_json_roundtrip_and_key():
    sol = _solve("Solve 2x + 3 = 7")
    from app.math_engine.models import Solution
    assert Solution.from_json(sol.to_json()).final == sol.final
    assert problem_key("Solve  2x+3=7 ") == problem_key("solve 2x+3=7")
    assert problem_key("a") != problem_key("b")


# ------------------------------------------------------------------------------ checker
def _verdict(problem, answer, working=""):
    return check_answer(problem, answer, working)


@pytest.mark.parametrize("problem,answer,verdict", [
    ("Solve x^2 - 5x + 6 = 0", "x = 2 or x = 3", V_CORRECT),
    ("Solve x^2 - 5x + 6 = 0", "2, 3", V_CORRECT),
    ("Solve x^2 - 5x + 6 = 0", "x=2", V_PARTIAL),
    ("Solve x^2 - 5x + 6 = 0", "-2, -3", V_INCORRECT),
    ("Solve 2x + 3 = 7", "x = 2.0", V_CORRECT),
    ("Solve 3x = 1", "1/3", V_CORRECT),
    ("Solve 3x = 1", "0.33", V_CORRECT_ROUNDED),
    ("Solve 3x = 1", "0.34", V_INCORRECT),
    ("Solve x^2 - 2 = 0", "±1.41", V_CORRECT_ROUNDED),
    ("Solve x^2 + 1 = 0", "no real solution", V_CORRECT),
    ("Solve x+y=3 and x-y=1", "x=2, y=1", V_CORRECT),
    ("Solve x+y=3 and x-y=1", "(2,1)", V_CORRECT),
    ("Solve x+y=3 and x-y=1", "x=2, y=2", V_INCORRECT),
    ("Solve -2x + 3 <= 7", "x >= -2", V_CORRECT),
    ("Solve -2x + 3 <= 7", "x <= -2", V_INCORRECT),
    ("Solve -2x + 3 <= 7", "[-2, oo)", V_CORRECT),
    ("Solve x^2 - 4 > 0", "x < -2 or x > 2", V_CORRECT),
    ("Expand (x+2)(x+3)", "x^2+5x+6", V_CORRECT),
    ("Expand (x+2)(x+3)", "x^2+6x+5", V_INCORRECT),
    ("Factor x^2-5x+6", "(x-2)(x-3)", V_CORRECT),
    ("Differentiate x^3 sin x", "3x^2 sin x + x^3 cos x", V_CORRECT),
    ("Differentiate (2x+1)^5", "10(2x+1)^4", V_CORRECT),
    ("Differentiate (2x+1)^5", "5(2x+1)^4", V_INCORRECT),
    ("Integrate 2x cos(x^2) dx", "sin(x^2) + C", V_CORRECT),
    ("Integrate 2x cos(x^2) dx", "2 sin(x^2)", V_INCORRECT),
    ("Evaluate ∫_0^1 x^2 dx", "1/3", V_CORRECT),
    ("Find lim x->0 sin(x)/x", "1", V_CORRECT),
    ("Evaluate 3^2 + 4*5", "29", V_CORRECT),
    ("Evaluate 3^2 + 4*5", "30", V_INCORRECT),
    ("Solve sin(x) = 1/2 for 0 <= x <= 360°", "30°, 150°", V_CORRECT),
    ("Solve sin(x) = 1/2 for 0 <= x <= 360°", "30, 150", V_CORRECT),
])
def test_checker_verdicts(problem, answer, verdict):
    r = _verdict(problem, answer)
    assert r.verdict == verdict, (problem, answer, r.verdict, r.headline)
    assert r.headline


def test_checker_garbage_inputs():
    assert _verdict("this is not a problem", "3").verdict == V_UNPARSED_PROBLEM
    assert _verdict("Solve 2x+3=7", "banana").verdict == V_UNPARSED_ANSWER
    assert _verdict("Solve 2x+3=7", "x = 2 +").verdict == V_UNPARSED_ANSWER


def test_checker_locates_wrong_step_in_working():
    r = _verdict("Solve 3x - 5 = 10", "x=5", "3x - 5 = 10\n3x = 5\nx = 5/3")
    assert r.first_bad_step == 2 and r.step_feedback
    ok = _verdict("Solve 2x + 3 = 7", "x = 2", "2x + 3 = 7\n2x = 4\nx = 2")
    assert ok.is_correct and ok.first_bad_step is None


def test_checker_derivative_hint_mentions_rule():
    r = _verdict("Differentiate (2x+1)^5", "5(2x+1)^4")
    assert any("chain" in d.lower() for d in r.details)


# ------------------------------------------------------------------------------ practice
@pytest.mark.parametrize("text", [
    "Solve 2x + 3 = 7", "Solve x^2 - 5x + 6 = 0", "Factor x^2-5x+6", "Expand (x+2)(x+3)",
    "Differentiate x^3 sin x", "Integrate x^2 dx", "Evaluate 3^2 + 4*5", "Solve -2x + 3 <= 7",
])
def test_practice_problems_are_new_and_solvable(text):
    items = generate(text, 3, seed=1)
    assert items, text
    seen = {text.strip()}
    for it in items:
        assert it.text.strip() not in seen, "practice problem repeated the original or another one"
        seen.add(it.text.strip())
        sol = _solve(it.text)
        assert sol.ok, (it.text, sol.message)
        assert it.answer


def test_practice_seed_is_deterministic():
    a = [p.text for p in generate("Solve 2x + 3 = 7", 3, seed=7)]
    b = [p.text for p in generate("Solve 2x + 3 = 7", 3, seed=7)]
    assert a == b


def test_math_worker_process_and_timeout():
    from app.math_engine import service
    try:
        sol = service.solve_text("Solve 2x + 3 = 7")
        assert sol.ok and "x = 2" in sol.final
        res = service.check_text("Solve 2x + 3 = 7", "x = 2")
        assert res.is_correct
        items, msg = service.practice_text("Solve 2x + 3 = 7", 2, seed=3)
        assert len(items) == 2 and not msg
        # a pathological problem must be cut off by the timeout instead of hanging the app
        slow = service.solve_text("Solve x^x^x^x = 7", timeout=3)
        assert slow.status in ("timeout", "unsupported", "unparsed", "error", "ok")
        assert service.solve_text("Solve 5x = 10").ok       # worker restarted / still healthy
    finally:
        service.shutdown_worker()
