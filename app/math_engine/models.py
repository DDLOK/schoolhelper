"""Result types shared by the solver, checker and GUI. `Solution` and `CheckResult` are plain data (picklable, JSON-able)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

STATUS_OK = "ok"
STATUS_UNPARSED = "unparsed"
STATUS_UNSUPPORTED = "unsupported"
STATUS_ERROR = "error"
STATUS_TIMEOUT = "timeout"


@dataclass
class Step:
    text: str                 # plain-English explanation
    math: str = ""            # the maths for this step (may be several lines)


@dataclass
class Solution:
    status: str = STATUS_OK
    kind: str = ""
    understood_as: str = ""
    steps: list[Step] = field(default_factory=list)
    final: str = ""           # human-readable final answer
    canon: str = ""           # canonical text of the answer
    notes: list[str] = field(default_factory=list)
    message: str = ""         # reason when status != ok

    @property
    def ok(self) -> bool:
        return self.status == STATUS_OK

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @staticmethod
    def from_json(text: str) -> "Solution":
        d = json.loads(text)
        d["steps"] = [Step(**s) for s in d.get("steps", [])]
        return Solution(**d)

    def to_text(self) -> str:
        lines = []
        if self.understood_as:
            lines.append(f"Problem: {self.understood_as}")
        if self.status != STATUS_OK:
            lines.append(self.message)
            return "\n".join(lines)
        n = 0
        for s in self.steps:
            if s.text:
                n += 1
                lines.append(f"Step {n}: {s.text}")
            if s.math:
                lines.extend("    " + m for m in s.math.splitlines())
        lines.append(f"Answer: {self.final}")
        lines.extend(f"Note: {n}" for n in self.notes)
        return "\n".join(lines)


# Check verdicts
V_CORRECT = "correct"
V_CORRECT_ROUNDED = "correct_rounded"
V_INCORRECT = "incorrect"
V_PARTIAL = "partial"
V_UNPARSED_ANSWER = "unparsed_answer"
V_UNPARSED_PROBLEM = "unparsed_problem"
V_CANNOT_CHECK = "cannot_check"


@dataclass
class CheckResult:
    verdict: str = V_CANNOT_CHECK
    headline: str = ""
    details: list[str] = field(default_factory=list)
    step_feedback: list[str] = field(default_factory=list)
    first_bad_step: Optional[int] = None     # 1-based index into the user's working lines

    @property
    def is_correct(self) -> bool:
        return self.verdict in (V_CORRECT, V_CORRECT_ROUNDED)

    def to_text(self) -> str:
        lines = [self.headline]
        lines.extend(self.details)
        if self.step_feedback:
            lines.append("")
            lines.append("Your working:")
            lines.extend(self.step_feedback)
        return "\n".join(lines)


@dataclass
class Reference:
    """What the solver knows, kept as SymPy objects for the checker. Never serialised."""

    kind: str
    answer_type: str                   # values | tuples | expr | antiderivative | set | none
    problem: Any = None                # ParsedProblem
    values: list = field(default_factory=list)
    tuples: list = field(default_factory=list)
    unknowns: list = field(default_factory=list)
    expr: Any = None
    var: Any = None
    solset: Any = None
    all_reals: bool = False
    no_solution: bool = False
    finite: bool = True                # False for infinite solution families (e.g. trig without a domain)
    approx: bool = False
    dne: bool = False                  # limit does not exist
    degrees: bool = False
    equation: Any = None               # original equation(s) for substitution checks
