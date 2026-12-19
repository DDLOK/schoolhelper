"""Run the maths in a separate process with a hard timeout.

SymPy can take forever on some inputs and cannot be interrupted inside a thread. So solving, checking and
practice generation run in a worker process that is killed and restarted when a call takes too long.
Everything crossing the process boundary is plain data (dicts / strings).
"""

from __future__ import annotations

import multiprocessing as mp
import threading
from dataclasses import asdict
from typing import Any, Optional

from app.math_engine.models import STATUS_TIMEOUT, CheckResult, Solution, Step

DEFAULT_TIMEOUT = 30.0


# ---- functions that run inside the worker process ------------------------------------------------

def _w_solve(text: str) -> dict:
    from app.math_engine.solver import solve_problem
    sol, _ = solve_problem(text)
    return asdict(sol)


def _w_check(problem: str, answer: str, working: str, tolerance: Optional[float]) -> dict:
    from app.math_engine.checker import check_answer
    return asdict(check_answer(problem, answer, working, tolerance))


def _w_practice(text: str, count: int, seed: Optional[int]) -> dict:
    from app.math_engine.practice import PracticeUnavailable, generate
    try:
        return {"ok": True, "items": [asdict(p) for p in generate(text, count, seed)]}
    except PracticeUnavailable as exc:
        return {"ok": False, "message": str(exc)}


_FUNCS = {"solve": _w_solve, "check": _w_check, "practice": _w_practice}


def _serve(conn) -> None:
    # Imported once so the first real request is fast.
    import sympy  # noqa: F401
    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            return
        if msg is None:
            return
        fn, args = msg
        try:
            conn.send(("ok", _FUNCS[fn](*args)))
        except BaseException as exc:  # noqa: BLE001 - report everything, never die silently
            try:
                conn.send(("error", f"{type(exc).__name__}: {exc}"))
            except Exception:  # noqa: BLE001
                return


class MathWorker:
    def __init__(self) -> None:
        self._ctx = mp.get_context("spawn")
        self._lock = threading.Lock()
        self._proc = None
        self._conn = None

    def _start(self) -> None:
        parent, child = self._ctx.Pipe()
        proc = self._ctx.Process(target=_serve, args=(child,), daemon=True)
        proc.start()
        child.close()
        self._proc, self._conn = proc, parent

    def _stop(self) -> None:
        try:
            if self._proc is not None and self._proc.is_alive():
                self._proc.terminate()
                self._proc.join(2)
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._conn is not None:
                self._conn.close()
        except Exception:  # noqa: BLE001
            pass
        self._proc = self._conn = None

    def call(self, fn: str, args: tuple, timeout: float = DEFAULT_TIMEOUT) -> tuple[str, Any]:
        """Returns ('ok', data) | ('error', message) | ('timeout', '')."""
        with self._lock:
            if self._proc is None or not self._proc.is_alive():
                self._stop()
                self._start()
            try:
                self._conn.send((fn, args))
                if not self._conn.poll(timeout):
                    self._stop()
                    return "timeout", ""
                return self._conn.recv()
            except (EOFError, OSError, BrokenPipeError) as exc:
                self._stop()
                return "error", f"The maths worker stopped unexpectedly ({type(exc).__name__})."

    def shutdown(self) -> None:
        with self._lock:
            try:
                if self._conn is not None:
                    self._conn.send(None)
            except Exception:  # noqa: BLE001
                pass
            self._stop()


_worker: Optional[MathWorker] = None
_worker_lock = threading.Lock()


def get_worker() -> MathWorker:
    global _worker
    with _worker_lock:
        if _worker is None:
            _worker = MathWorker()
        return _worker


def shutdown_worker() -> None:
    global _worker
    with _worker_lock:
        if _worker is not None:
            _worker.shutdown()
            _worker = None


# ---- public helpers (thread-safe) ----------------------------------------------------------------

def _solution_from_dict(d: dict) -> Solution:
    d = dict(d)
    d["steps"] = [Step(**s) for s in d.get("steps", [])]
    return Solution(**d)


def solve_text(text: str, timeout: float = DEFAULT_TIMEOUT) -> Solution:
    state, data = get_worker().call("solve", (text,), timeout)
    if state == "ok":
        return _solution_from_dict(data)
    if state == "timeout":
        return Solution(status=STATUS_TIMEOUT, message=f"This took longer than {int(timeout)} seconds, so I stopped. It is probably too hard for the built-in solver.")
    return Solution(status="error", message=str(data))


def check_text(problem: str, answer: str, working: str = "", tolerance: Optional[float] = None, timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    state, data = get_worker().call("check", (problem, answer, working, tolerance), timeout)
    if state == "ok":
        return CheckResult(**data)
    if state == "timeout":
        return CheckResult(verdict="cannot_check", headline=f"Checking took longer than {int(timeout)} seconds, so I stopped.")
    return CheckResult(verdict="cannot_check", headline="Checking failed.", details=[str(data)])


def practice_text(text: str, count: int = 3, seed: Optional[int] = None, timeout: float = DEFAULT_TIMEOUT) -> tuple[list[dict], str]:
    state, data = get_worker().call("practice", (text, count, seed), timeout)
    if state == "ok":
        if data.get("ok"):
            return data["items"], ""
        return [], data.get("message", "No practice problems could be made.")
    if state == "timeout":
        return [], f"Making practice problems took longer than {int(timeout)} seconds."
    return [], str(data)
