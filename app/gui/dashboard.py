"""Dashboard: combined assignments from both platforms, filters, search, Sync now."""

from __future__ import annotations

import html
from datetime import datetime
from typing import Optional

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog, QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QProgressBar,
    QPushButton, QSplitter, QTableView, QTextBrowser, QVBoxLayout, QWidget,
)

from app.constants import ALL_PLATFORMS, PLATFORM_LABELS, STATUS_LABELS
from app.context import AppContext
from app.gui.theme import urgency_colors
from app.gui.workers import Worker, WorkerPool
from app.services.export import assignments_to_web_json
from app.models import URGENCY_LABELS, Assignment, Urgency, urgency
from app.services.sync import SyncOutcome

COLUMNS = ("Platform", "Title", "Subject", "Due", "Status", "Urgency")
SORT_ROLE = Qt.ItemDataRole.UserRole + 1
ITEM_ROLE = Qt.ItemDataRole.UserRole
_URGENCY_ORDER = {Urgency.OVERDUE: 0, Urgency.DUE_24H: 1, Urgency.DUE_WEEK: 2, Urgency.LATER: 3,
                  Urgency.NO_DATE: 4, Urgency.DONE: 5}


def format_due(dt: Optional[datetime]) -> str:
    return "—" if dt is None else dt.astimezone().strftime("%a %d %b %Y, %H:%M")


class AssignmentModel(QAbstractTableModel):
    def __init__(self) -> None:
        super().__init__()
        self._items: list[Assignment] = []
        self._theme = "dark"

    def set_items(self, items: list[Assignment]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def set_theme(self, theme: str) -> None:
        self._theme = theme
        if self._items:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._items) - 1, len(COLUMNS) - 1))

    def item(self, row: int) -> Assignment:
        return self._items[row]

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section]
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        a = self._items[index.row()]
        urg = urgency(a.due_at, a.status)
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return (PLATFORM_LABELS.get(a.platform, a.platform), a.title, a.subject or "—", format_due(a.due_at),
                    STATUS_LABELS.get(a.status, a.status), URGENCY_LABELS[urg])[col]
        if role == Qt.ItemDataRole.BackgroundRole:
            return urgency_colors(self._theme, urg)[0]
        if role == Qt.ItemDataRole.ForegroundRole:
            return urgency_colors(self._theme, urg)[1]
        if role == ITEM_ROLE:
            return a
        if role == SORT_ROLE:
            if col == 3:
                return a.due_at.timestamp() if a.due_at else float("inf")
            if col == 5:
                return _URGENCY_ORDER[urg]
            return str(self.data(index, Qt.ItemDataRole.DisplayRole)).lower()
        return None


class AssignmentFilter(QSortFilterProxyModel):
    def __init__(self) -> None:
        super().__init__()
        self.platform = ""
        self.subject = ""
        self.text = ""
        self.setSortRole(SORT_ROLE)

    def set_filters(self, platform: str, subject: str, text: str) -> None:
        self.platform, self.subject, self.text = platform, subject, text.strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:
        a: Assignment = self.sourceModel().item(row)
        if self.platform and a.platform != self.platform:
            return False
        if self.subject and a.subject != self.subject:
            return False
        if self.text and self.text not in f"{a.title} {a.subject} {a.description}".lower():
            return False
        return True


def detail_html(a: Assignment) -> str:
    esc = html.escape
    parts = [f"<h3>{esc(a.title)}</h3>",
             f"<p>{esc(PLATFORM_LABELS.get(a.platform, a.platform))} · {esc(a.subject or 'no subject')}<br>"
             f"Due: {esc(format_due(a.due_at))} · Status: {esc(STATUS_LABELS.get(a.status, a.status))}</p>"]
    if a.description:
        parts.append("<p>" + esc(a.description).replace("\n", "<br>") + "</p>")
    if a.attachments:
        parts.append("<p><b>Attachments</b></p><ul>")
        for f in a.attachments:
            url = str(f.get("url", ""))
            if url.lower().startswith(("http://", "https://")):
                parts.append(f'<li><a href="{esc(url, quote=True)}">{esc(str(f.get("name", url)))}</a></li>')
            else:
                parts.append(f"<li>{esc(str(f.get('name', '')))}</li>")
        parts.append("</ul>")
    if a.url.lower().startswith(("http://", "https://")):
        parts.append(f'<p><a href="{esc(a.url, quote=True)}">Open on the website</a></p>')
    return "".join(parts)


class DashboardPage(QWidget):
    synced = Signal(list)             # list[SyncOutcome]
    data_changed = Signal()

    def __init__(self, ctx: AppContext, pool: WorkerPool) -> None:
        super().__init__()
        self.ctx = ctx
        self.pool = pool
        self._sync_worker: Optional[Worker] = None
        self._manual_buttons: dict[str, QPushButton] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        title = QLabel("Dashboard")
        title.setObjectName("title")
        root.addWidget(title)

        bar = QHBoxLayout()
        self.platform_box = QComboBox()
        self.platform_box.addItem("All platforms", "")
        for p in ALL_PLATFORMS:
            self.platform_box.addItem(PLATFORM_LABELS[p], p)
        self.subject_box = QComboBox()
        self.subject_box.setMinimumWidth(160)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search title, subject, description…")
        self.search.setClearButtonEnabled(True)
        self.export_btn = QPushButton("Export for web")
        self.export_btn.setToolTip("Save your assignments as a file you can import on the UNBEATABLE website")
        self.sync_btn = QPushButton("Sync now")
        self.sync_btn.setObjectName("primary")
        for w in (self.platform_box, self.subject_box):
            bar.addWidget(w)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.export_btn)
        bar.addWidget(self.sync_btn)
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

        self.model = AssignmentModel()
        self.proxy = AssignmentFilter()
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(3, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setStretchLastSection(False)

        self.empty = QLabel("")
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)

        self.detail = QTextBrowser()
        self.detail.setOpenLinks(False)
        self.detail.anchorClicked.connect(self._open_link)
        self.detail.setPlaceholderText("Select an assignment to see its details.")

        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(self.table, 1)
        lv.addWidget(self.empty)
        split.addWidget(left)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        root.addWidget(split, 1)

        self.status = QLabel("")
        self.status.setObjectName("muted")
        root.addWidget(self.status)

        self.platform_box.currentIndexChanged.connect(self._filters_changed)
        self.subject_box.currentIndexChanged.connect(self._filters_changed)
        self.search.textChanged.connect(self._filters_changed)
        self.sync_btn.clicked.connect(lambda: self.start_sync())
        self.export_btn.clicked.connect(self.export_for_web)
        self.table.selectionModel().selectionChanged.connect(self._selection_changed)

        self.reload()

    # ------------------------------------------------------------------- data
    def reload(self) -> None:
        items = self.ctx.db.list_assignments()
        self.model.set_items(items)
        current = self.subject_box.currentData() or ""
        self.subject_box.blockSignals(True)
        self.subject_box.clear()
        self.subject_box.addItem("All subjects", "")
        for s in sorted({a.subject for a in items if a.subject}, key=str.lower):
            self.subject_box.addItem(s, s)
        idx = self.subject_box.findData(current)
        self.subject_box.setCurrentIndex(max(idx, 0))
        self.subject_box.blockSignals(False)
        self._filters_changed()
        self._update_status()

    def set_theme(self, theme: str) -> None:
        self.model.set_theme(theme)

    def _filters_changed(self) -> None:
        self.proxy.set_filters(self.platform_box.currentData() or "", self.subject_box.currentData() or "",
                               self.search.text())
        total = self.model.rowCount()
        shown = self.proxy.rowCount()
        if total == 0:
            self.empty.setText("No assignments cached yet.\nAdd your ManageBac / iMath account in Settings, "
                               "then press “Sync now”.")
        elif shown == 0:
            self.empty.setText("Nothing matches the current filters.")
        else:
            self.empty.setText("")
        self.empty.setVisible(bool(self.empty.text()))

    def _selection_changed(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            self.detail.clear()
            return
        a = self.proxy.mapToSource(rows[0]).data(ITEM_ROLE)
        self.detail.setHtml(detail_html(a))

    @staticmethod
    def _open_link(url: QUrl) -> None:
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)

    def _update_status(self) -> None:
        parts = []
        for p in ALL_PLATFORMS:
            st = self.ctx.db.get_sync_state(p)
            if not st:
                continue
            when = st["last_success_at"]
            stamp = datetime.fromisoformat(when).astimezone().strftime("%d %b %H:%M") if when else "never"
            parts.append(f"{PLATFORM_LABELS[p]}: {'OK' if st['ok'] else 'failed'} (last success {stamp})")
        self.status.setText(" · ".join(parts) if parts else "Not synced yet. Showing cached data only.")

    def export_for_web(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export for the website", "unbeatable-assignments.json",
                                              "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(assignments_to_web_json(self.ctx.db.list_assignments()))
            self.status.setText(f"Exported to {path}. On the website: Dashboard → Import JSON.")
        except OSError as exc:
            self.status.setText(f"Could not write the file: {exc.strerror or exc}")

    # ------------------------------------------------------------------- sync
    @property
    def syncing(self) -> bool:
        return self._sync_worker is not None

    def start_sync(self, interactive: bool = True) -> None:
        if self._sync_worker is not None:
            return
        self.sync_btn.setEnabled(False)
        self.progress.show()
        self.banner.hide()
        self._clear_manual_buttons()
        sync = self.ctx.sync

        def job(progress, cancelled):
            return sync.sync_all(progress=progress, should_cancel=cancelled)

        w = Worker(job)
        w.progress.connect(lambda m: self.status.setText(m))
        w.succeeded.connect(lambda r: self._sync_done(r, interactive))
        w.failed.connect(lambda m: self._sync_done([SyncOutcome("", False, m)], interactive))
        self._sync_worker = self.pool.start(w)

    def _sync_done(self, outcomes: list[SyncOutcome], interactive: bool) -> None:
        self._sync_worker = None
        self.sync_btn.setEnabled(True)
        self.progress.hide()
        self.reload()
        problems = [o for o in outcomes if not o.ok]
        warnings = [w for o in outcomes for w in o.warnings]
        lines = [o.message for o in problems] + warnings
        if not outcomes and interactive:
            lines = ["No accounts are set up yet — add ManageBac and/or iMath in Settings."]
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
        self.sync_btn.setEnabled(False)
        self.progress.show()
        sync = self.ctx.sync

        def job(progress, cancelled):
            res = sync.manual_login(platform, should_cancel=cancelled, progress=progress)
            if res.ok:
                res = sync.sync_platform(platform, progress=progress, should_cancel=cancelled)
            return [res]

        w = Worker(job)
        w.progress.connect(lambda m: self.status.setText(m))
        w.succeeded.connect(lambda r: self._sync_done(r, True))
        w.failed.connect(lambda m: self._sync_done([SyncOutcome(platform, False, m)], True))
        self._sync_worker = self.pool.start(w)
