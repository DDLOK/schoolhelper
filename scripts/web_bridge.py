"""Glue between the browser (JavaScript) and the maths engine. Runs inside Pyodide; pure Python, no I/O.

Every function takes plain strings/numbers and returns a JSON string, mirroring app/math_engine/service.py.
"""

import json
from dataclasses import asdict


def solve(text):
    from app.math_engine.solver import solve_problem
    solution, _ = solve_problem(text)
    return json.dumps(asdict(solution))


def check(problem, answer, working):
    from app.math_engine.checker import check_answer
    return json.dumps(asdict(check_answer(problem, answer, working, None)))


def practice(text, count, seed):
    from app.math_engine.practice import PracticeUnavailable, generate
    try:
        items = [asdict(p) for p in generate(text, int(count), int(seed))]
        return json.dumps({"ok": True, "items": items})
    except PracticeUnavailable as exc:
        return json.dumps({"ok": False, "message": str(exc)})
