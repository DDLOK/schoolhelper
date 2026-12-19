"""iMath page: problems from the cache (or any text you paste), Solve, Check my answer, Practice.

The site is never written to: answers are typed into THIS app, not into iMath.
"""

from __future__ import annotations

import html
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton,
    QSplitter, QTextBrowser, QVBoxLayout, QWidget,
)

from app.constants import PLATFORM_IMATH
from app.context import AppContext
from app.gui.workers import Worker, WorkerPool
from app.math_engine import service as math_service
from app.math_engine.models import CheckResult, Solution
from app.math_engine.solver import problem_key
from app.models import ImathProblem

CUSTOM = "__custom__"


def solution_html(sol: Solution) -> str:
    esc = html.escape
    out = []
    if sol.understood_as:
        out.append(f"<p><b>I read the problem as:</b> {esc(sol.understood_as)}</p>")
    if not sol.ok:
        out.append(f"<p>{esc(sol.message).replace(chr(10), '<br>')}</p>")
        return "".join(out)
    n = 0
    for s in sol.steps:
        if s.text:
            n += 1
            out.append(f"<p><b>Step {n}.</b> {esc(s.text)}</p>")
        if s.math:
            out.append("<pre style='margin-left:18px'>" + esc(s.math) + "</pre>")
    out.append(f"<h3>Answer: {esc(sol.final)}</h3>")
    for note in sol.notes:
        out.append(f"<p><i>Note: {esc(note)}</i></p>")
    return "".join(out)


def check_html(res: CheckResult) -> str:
    esc = html.escape
    colour = "#4cc38a" if res.is_correct else ("#f5a524" if res.verdict in ("partial", "correct_rounded") else "#ff6b6b")
    out = [f"<h3 style='color:{colour}'>{esc(res.headline)}</h3>"]
    for d in res.details:
        out.append(f"<p>{esc(d)}</p>")
    if res.step_feedback:
        out.append("<p><b>Your working</b></p>")
        for line in res.step_feedback:
            out.append(f"<p style='margin-left:12px'>{esc(line)}</p>")
    return "".join(out)


class ImathPage(QWidget):
    def __init__(self, ctx: AppContext, pool: WorkerPool) -> None:
        super().__init__()
        self.ctx = ctx
        self.pool = pool
        self._busy: Optional[Worker] = None
        self._problem_text = ""
        self._practice: list[dict] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        title = QLabel("iMath")
        title.setObjectName("title")
        root.addWidget(title)
        note = QLabel("Read-only: this app never types into or submits anything on iMath. "
                      "Enter your answers in the box below, not on the site.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        root.addWidget(note)

        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split, 1)

        # left: problem list
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setWordWrap(True)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        lv.addWidget(self.list, 1)
        self.refresh_btn = QPushButton("Reload from cache")
        lv.addWidget(self.refresh_btn)
        split.addWidget(left)

        # right: problem + tools
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(8)
        self.problem_view = QTextBrowser()
        self.problem_view.setMaximumHeight(190)
        self.problem_view.setOpenLinks(False)
        rv.addWidget(self.problem_view)
        self.custom = QPlainTextEdit()
        self.custom.setPlaceholderText("Paste or type any problem here, e.g. “Solve 2x^2 - 8 = 0”")
        self.custom.setMaximumHeight(90)
        rv.addWidget(self.custom)

        actions = QHBoxLayout()
        self.solve_btn = QPushButton("Solve")
        self.solve_btn.setObjectName("primary")
        self.practice_btn = QPushButton("Practice similar problems")
        actions.addWidget(self.solve_btn)
        actions.addWidget(self.practice_btn)
        actions.addStretch(1)
        rv.addLayout(actions)

        check = QFrame()
        check.setObjectName("card")
        cv = QVBoxLayout(check)
        cv.addWidget(QLabel("Check my answer"))
        row = QHBoxLayout()
        self.answer = QLineEdit()
        self.answer.setPlaceholderText("Your final answer, e.g. x = 2 or x = -2")
        self.check_btn = QPushButton("Check")
        row.addWidget(self.answer, 1)
        row.addWidget(self.check_btn)
        cv.addLayout(row)
        self.working_toggle = QCheckBox("Also check my working (one step per line)")
        self.working = QPlainTextEdit()
        self.working.setPlaceholderText("2x^2 - 8 = 0\n2x^2 = 8\nx^2 = 4\nx = 2 or x = -2")
        self.working.setMaximumHeight(110)
        self.working.hide()
        cv.addWidget(self.working_toggle)
        cv.addWidget(self.working)
        rv.addWidget(check)

        self.output = QTextBrowser()
        self.output.setPlaceholderText("Solutions, feedback and practice problems appear here.")
        rv.addWidget(self.output, 1)
        self.busy_label = QLabel("")
        self.busy_label.setObjectName("muted")
        rv.addWidget(self.busy_label)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)

        self.list.currentItemChanged.connect(self._selected)
        self.refresh_btn.clicked.connect(self.reload)
        self.solve_btn.clicked.connect(self._solve)
        self.check_btn.clicked.connect(self._check)
        self.practice_btn.clicked.connect(self._practice_clicked)
        self.working_toggle.toggled.connect(self.working.setVisible)
        self.answer.returnPressed.connect(self._check)
        self.reload()

    # ------------------------------------------------------------------ list
    def reload(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        custom = QListWidgetItem("✎  My own problem…")
        custom.setData(Qt.ItemDataRole.UserRole, CUSTOM)
        self.list.addItem(custom)
        titles = {a.id: a.title for a in self.ctx.db.list_assignments(PLATFORM_IMATH)}
        for p in self.ctx.db.list_problems():
            label = f"{titles.get(p.assignment_id, 'Assignment')} — #{p.position}"
            preview = p.text.replace("\n", " ")
            it = QListWidgetItem(f"{label}\n{preview[:70]}{'…' if len(preview) > 70 else ''}")
            it.setData(Qt.ItemDataRole.UserRole, p)
            self.list.addItem(it)
        self.list.blockSignals(False)
        self.list.setCurrentRow(0)
        self._selected(self.list.currentItem(), None)

    def _selected(self, item: Optional[QListWidgetItem], _prev) -> None:
        if item is None:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        self.output.clear()
        if data == CUSTOM:
            self.custom.show()
            self.problem_view.setHtml("<p><i>Type or paste a problem in the box below.</i></p>")
            self._problem_text = self.custom.toPlainText().strip()
            return
        self.custom.hide()
        p: ImathProblem = data
        self._problem_text = p.text
        body = "<p>" + html.escape(p.text).replace("\n", "<br>") + "</p>"
        for path in p.images:
            body += f'<p><img src="{html.escape(path, quote=True)}" style="max-width:100%"></p>'
        self.problem_view.setHtml(body)

    def current_problem(self) -> str:
        item = self.list.currentItem()
        if item is not None and item.data(Qt.ItemDataRole.UserRole) == CUSTOM:
            return self.custom.toPlainText().strip()
        return self._problem_text

    # ---------------------------------------------------------------- running
    def _run(self, label: str, job, on_done) -> None:
        if self._busy is not None:
            return
        self._set_busy(label)
        w = Worker(lambda progress, cancelled: job())
        w.succeeded.connect(lambda r: (self._set_busy(""), on_done(r)))
        w.failed.connect(lambda m: (self._set_busy(""), self.output.setHtml(f"<p>{html.escape(m)}</p>")))
        self._busy = self.pool.start(w)

    def _set_busy(self, label: str) -> None:
        if not label:
            self._busy = None
        self.busy_label.setText(label)
        for b in (self.solve_btn, self.check_btn, self.practice_btn):
            b.setEnabled(not label)

    def _need_problem(self) -> Optional[str]:
        text = self.current_problem()
        if not text:
            self.output.setHtml("<p>Choose a problem on the left, or type one in the box.</p>")
            return None
        return text

    def _solve(self) -> None:
        text = self._need_problem()
        if text is None:
            return
        key = problem_key(text)
        cached = self.ctx.db.get_solution(key)
        if cached:
            try:
                self.output.setHtml(solution_html(Solution.from_json(cached)))
                return
            except (ValueError, TypeError, KeyError):
                pass

        def done(sol: Solution) -> None:
            if sol.ok:
                self.ctx.db.put_solution(key, sol.to_json())   # only successful solutions are cached
            self.output.setHtml(solution_html(sol))

        self._run("Solving…", lambda: math_service.solve_text(text), done)

    def _check(self) -> None:
        text = self._need_problem()
        if text is None:
            return
        answer = self.answer.text().strip()
        if not answer:
            self.output.setHtml("<p>Type your answer in the box first.</p>")
            return
        working = self.working.toPlainText() if self.working_toggle.isChecked() else ""
        self._run("Checking…", lambda: math_service.check_text(text, answer, working),
                  lambda r: self.output.setHtml(check_html(r)))

    def _practice_clicked(self) -> None:
        text = self._need_problem()
        if text is None:
            return

        def done(res) -> None:
            items, message = res
            self._practice = items
            if not items:
                self.output.setHtml(f"<p>{html.escape(message)}</p>")
                return
            body = ["<h3>Practice problems</h3><p>Same type, different numbers. Solve them yourself, then paste "
                    "one into “My own problem…” to check your answer.</p>"]
            for i, it in enumerate(items, 1):
                body.append(f"<p><b>{i}.</b> {html.escape(it['text'])}<br>"
                            f"<a href='reveal:{i}'>show answer</a></p>")
            self.output.setOpenLinks(False)
            self.output.setHtml("".join(body))

        self._run("Making practice problems…", lambda: math_service.practice_text(text, 3), done)
        try:
            self.output.anchorClicked.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.output.anchorClicked.connect(self._reveal)

    def _reveal(self, url) -> None:
        if url.scheme() != "reveal":
            return
        try:
            i = int(url.path() or url.toString().split(":", 1)[1])
            item = self._practice[i - 1]
        except (ValueError, IndexError):
            return
        self.output.append(f"<p><b>{i}. Answer:</b> {html.escape(item.get('answer', '?'))}</p>")
