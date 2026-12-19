"""Homework dashboard: a headline that says what needs attention, then the work grouped by day.

Each row has a coloured bar (urgency), the due time as the big numeral, the title and where it comes from. Click a row
to see its details. Everything here is read-only: the app never changes anything on ManageBac or iMath.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from app.constants import ALL_PLATFORMS, PLATFORM_LABELS, STATUS_LABELS
from app.context import AppContext
from app.gui.icons import ui_icon
from app.gui.workers import Worker, WorkerPool
from app.models import Assignment, urgency
from app.services.export import assignments_to_web_json
from app.services.agenda import due_clock, group_assignments, relative_due, summary_text
from app.services.sync import SyncOutcome


def _open_http(url: str) -> None:
    if url.lower().startswith(("http://", "https://")):
        QDesktopServices.openUrl(QUrl(url))


class HomeworkRow(QFrame):
    """One assignment. Clicking anywhere on it expands or collapses its details."""

    def __init__(self, a: Assignment, now: Optional[datetime] = None) -> None:
        super().__init__()
        self.assignment = a
        urg = urgency(a.due_at, a.status, now)
        self.setObjectName("row")
        self.setProperty("urgency", urg.value)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 14, 10)
        outer.setSpacing(0)
        top = QHBoxLayout()
        top.setSpacing(14)

        clock = QLabel(due_clock(a))
        clock.setObjectName("rowTime")
        clock.setFixedWidth(64)
        clock.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)

        middle = QVBoxLayout()
        middle.setSpacing(1)
        title = QLabel(a.title)
        title.setObjectName("rowTitle")
        title.setWordWrap(True)
        bits = [a.subject, PLATFORM_LABELS.get(a.platform, a.platform), STATUS_LABELS.get(a.status, a.status)]
        meta = QLabel("   ".join(b for b in bits if b))
        meta.setObjectName("muted")
        middle.addWidget(title)
        middle.addWidget(meta)

        rel = QLabel(relative_due(a, now))
        rel.setObjectName("rowRel")
        rel.setProperty("urgency", urg.value)
        rel.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)

        top.addWidget(clock)
        top.addLayout(middle, 1)
        top.addWidget(rel)
        outer.addLayout(top)

        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(78, 6, 0, 0)
        bl.setSpacing(4)
        if a.description:
            text = QLabel(a.description)
            text.setObjectName("rowBody")
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            bl.addWidget(text)
        for f in a.attachments:
            url = str(f.get("url", ""))
            if url.lower().startswith(("http://", "https://")):
                btn = QPushButton(f"Attachment: {f.get('name') or url}")
                btn.setObjectName("link")
                btn.clicked.connect(lambda _=False, u=url: _open_http(u))
                bl.addWidget(btn)
        if a.url.lower().startswith(("http://", "https://")):
            btn = QPushButton(f"Open on {PLATFORM_LABELS.get(a.platform, 'the website')}")
            btn.setObjectName("link")
            btn.clicked.connect(lambda _=False, u=a.url: _open_http(u))
            bl.addWidget(btn)
        if not a.description and not a.attachments and not a.url:
            none = QLabel("No more details were found for this one.")
            none.setObjectName("muted")
            bl.addWidget(none)
        self.body.hide()
        outer.addWidget(self.body)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.body.setVisible(not self.body.isVisible())
        super().mousePressEvent(event)


class DashboardPage(QWidget):
    synced = Signal(list)             # list[SyncOutcome]
    data_changed = Signal()

    def __init__(self, ctx: AppContext, pool: WorkerPool) -> None:
        super().__init__()
        self.ctx = ctx
        self.pool = pool
        self._sync_worker: Optional[Worker] = None
        self._manual_buttons: dict[str, QPushButton] = {}
        self._items: list[Assignment] = []
        self._platform = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 18)
        root.setSpacing(12)

        head = QHBoxLayout()
        self.headline = QLabel("")
        self.headline.setObjectName("headline")
        self.headline.setWordWrap(True)
        self.sync_btn = QPushButton("Sync now")
        self.sync_btn.setObjectName("primary")
        self.export_btn = QPushButton("Export for web")
        self.export_btn.setToolTip("Save your homework list as a file you can import on the website. No passwords included.")
        head.addWidget(self.headline, 1)
        head.addWidget(self.export_btn, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.sync_btn, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.platform_group = QButtonGroup(self)
        self.platform_group.setExclusive(True)
        self.platform_buttons: dict[str, QPushButton] = {}
        options = [("All", "")] + [(PLATFORM_LABELS[p], p) for p in ALL_PLATFORMS]
        for i, (label, value) in enumerate(options):
            b = QPushButton(label)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.setProperty("pos", "first" if i == 0 else "last" if i == len(options) - 1 else "mid")
            b.setProperty("value", value)
            self.platform_group.addButton(b)
            self.platform_buttons[value] = b
            seg.addWidget(b)
        self.subject_box = QComboBox()
        self.subject_box.setMinimumWidth(150)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search")
        self.search.setClearButtonEnabled(True)
        self.show_done = QCheckBox("Show done")
        bar.addLayout(seg)
        bar.addWidget(self.subject_box)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.show_done)
        root.addLayout(bar)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        root.addWidget(self.progress)

        self.banner = QLabel("")
        self.banner.setObjectName("banner")
        self.banner.setWordWrap(True)
        self.banner.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.banner.hide()
        root.addWidget(self.banner)
        self.manual_row = QHBoxLayout()
        self.manual_row.setContentsMargins(0, 0, 0, 0)
        root.addLayout(self.manual_row)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.list_layout = QVBoxLayout(self.content)
        self.list_layout.setContentsMargins(0, 0, 8, 0)
        self.list_layout.setSpacing(6)
        self.scroll.setWidget(self.content)
        root.addWidget(self.scroll, 1)

        self.status = QLabel("")
        self.status.setObjectName("muted")
        root.addWidget(self.status)

        self.platform_group.buttonClicked.connect(self._filters_changed)
        self.subject_box.currentIndexChanged.connect(self._rebuild)
        self.search.textChanged.connect(self._rebuild)
        self.show_done.toggled.connect(self._rebuild)
        self.sync_btn.clicked.connect(lambda: self.start_sync())
        self.export_btn.clicked.connect(self.export_for_web)

        self.reload()

    # ------------------------------------------------------------------- data
    def reload(self) -> None:
        self._items = self.ctx.db.list_assignments()
        current = self.subject_box.currentData() or ""
        self.subject_box.blockSignals(True)
        self.subject_box.clear()
        self.subject_box.addItem("All subjects", "")
        for s in sorted({a.subject for a in self._items if a.subject}, key=str.lower):
            self.subject_box.addItem(s, s)
        self.subject_box.setCurrentIndex(max(self.subject_box.findData(current), 0))
        self.subject_box.blockSignals(False)
        self.headline.setText(summary_text(self._items))
        self._rebuild()
        self._update_status()

    def set_icons(self, color: str) -> None:
        self.sync_btn.setIcon(ui_icon("sync", "#ffffff"))
        self.export_btn.setIcon(ui_icon("export", color))

    def set_theme(self, theme: str) -> None:
        """Colours come from the application style sheet; rebuild so every row is re-polished."""
        self._rebuild()

    def _filters_changed(self, button=None) -> None:
        if button is not None:
            self._platform = button.property("value") or ""
        self._rebuild()

    def visible_items(self) -> list[Assignment]:
        q = self.search.text().strip().lower()
        subject = self.subject_box.currentData() or ""
        out = []
        for a in self._items:
            if self._platform and a.platform != self._platform:
                continue
            if subject and a.subject != subject:
                continue
            if q and q not in f"{a.title} {a.subject} {a.description}".lower():
                continue
            out.append(a)
        return out

    def row_count(self) -> int:
        return sum(1 for i in range(self.list_layout.count())
                   if isinstance(self.list_layout.itemAt(i).widget(), HomeworkRow))

    def _rebuild(self, *_args) -> None:
        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)       # gone from the screen at once, freed on the next event-loop turn
                widget.deleteLater()
        visible = self.visible_items()
        groups = group_assignments(visible, show_done=self.show_done.isChecked())
        if not groups:
            if not self._items:
                text = "Nothing here yet.\nAdd your ManageBac and iMath logins in Settings, then press Sync now."
            elif not visible:
                text = "No homework matches these filters."
            else:
                text = "All caught up. Nothing left to do."
            label = QLabel(text)
            label.setObjectName("empty")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            self.list_layout.addSpacing(60)
            self.list_layout.addWidget(label)
        for g in groups:
            title = QLabel(f"{g.title}   {len(g.items)}" if g.key in ("overdue", "later", "none", "done") else g.title)
            title.setObjectName("groupTitle")
            title.setProperty("overdue", g.key == "overdue")
            self.list_layout.addWidget(title)
            for a in g.items:
                self.list_layout.addWidget(HomeworkRow(a))
        self.list_layout.addStretch(1)

    def _update_status(self) -> None:
        parts = []
        for p in ALL_PLATFORMS:
            st = self.ctx.db.get_sync_state(p)
            if not st:
                continue
            when = st["last_success_at"]
            stamp = datetime.fromisoformat(when).astimezone().strftime("%d %b %H:%M") if when else "never"
            parts.append(f"{PLATFORM_LABELS[p]} {'synced' if st['ok'] else 'failed'}, last success {stamp}")
        self.status.setText("   ".join(parts) if parts else "Not synced yet. Showing saved data only.")

    def export_for_web(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export for web", "unbeatable-homework.json", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(assignments_to_web_json(self._items))
        except OSError as exc:
            self.status.setText(f"Could not save the file: {exc.strerror or exc}")
            return
        self.status.setText(f"Saved {len(self._items)} items to {path}. Import it on the website.")

    # ------------------------------------------------------------------- sync
    @property
    def syncing(self) -> bool:
        return self._sync_worker is not None

    def start_sync(self, interactive: bool = True) -> None:
        if self._sync_worker is not None:
            return
        self._begin_work()
        sync = self.ctx.sync

        def job(progress, cancelled):
            return sync.sync_all(progress=progress, should_cancel=cancelled)

        w = Worker(job)
        w.progress.connect(self.status.setText)
        w.succeeded.connect(lambda r: self._sync_done(r, interactive))
        w.failed.connect(lambda m: self._sync_done([SyncOutcome("", False, m)], interactive))
        self._sync_worker = self.pool.start(w)

    def _begin_work(self) -> None:
        self.sync_btn.setEnabled(False)
        self.sync_btn.setText("Syncing…")
        self.progress.show()
        self.banner.hide()
        self._clear_manual_buttons()

    def _sync_done(self, outcomes: list[SyncOutcome], interactive: bool) -> None:
        self._sync_worker = None
        self.sync_btn.setEnabled(True)
        self.sync_btn.setText("Sync now")
        self.progress.hide()
        self.reload()
        problems = [o for o in outcomes if not o.ok]
        lines = [o.message for o in problems] + [w for o in outcomes for w in o.warnings]
        if not outcomes and interactive:
            lines = ["No accounts are set up yet. Add ManageBac and iMath in Settings."]
        if lines:
            self.banner.setText("\n".join(lines))
            self.banner.show()
        for o in problems:
            if o.needs_manual_login:
                self._add_manual_button(o.platform)
        self.synced.emit(outcomes)
        self.data_changed.emit()

    # ------------------------------------------------------------ manual login
    def _clear_manual_buttons(self) -> None:
        for b in self._manual_buttons.values():
            b.deleteLater()
        self._manual_buttons.clear()

    def _add_manual_button(self, platform: str) -> None:
        btn = QPushButton(f"Log in to {PLATFORM_LABELS.get(platform, platform)} in a browser window")
        btn.clicked.connect(lambda _=False, p=platform: self.start_manual_login(p))
        self.manual_row.addWidget(btn)
        self._manual_buttons[platform] = btn

    def start_manual_login(self, platform: str) -> None:
        if self._sync_worker is not None:
            return
        self._begin_work()
        sync = self.ctx.sync

        def job(progress, cancelled):
            res = sync.manual_login(platform, should_cancel=cancelled, progress=progress)
            if res.ok:
                res = sync.sync_platform(platform, progress=progress, should_cancel=cancelled)
            return [res]

        w = Worker(job)
        w.progress.connect(self.status.setText)
        w.succeeded.connect(lambda r: self._sync_done(r, True))
        w.failed.connect(lambda m: self._sync_done([SyncOutcome(platform, False, m)], True))
        self._sync_worker = self.pool.start(w)
