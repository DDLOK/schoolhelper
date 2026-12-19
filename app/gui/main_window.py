"""Main window: sidebar, pages, tray icon, auto-sync timer, 24-hour notifications."""

from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QMenu, QPushButton, QStackedWidget,
    QSystemTrayIcon, QVBoxLayout, QWidget,
)

from app.constants import APP_NAME
from app.context import AppContext
from app.gui.dashboard import DashboardPage
from app.gui.imath_page import ImathPage
from app.gui.settings_page import SettingsPage
from app.gui.theme import stylesheet
from app.gui.workers import WorkerPool
from app.services import notifier

NOTIFY_CHECK_MS = 5 * 60 * 1000


def make_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#6c8cff"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(2, 2, 60, 60, 14, 14)
    p.setPen(QColor("#0b1020"))
    f = QFont("Segoe UI", 32)
    f.setBold(True)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, APP_NAME[:1])
    p.end()
    return QIcon(pm)


class MainWindow(QMainWindow):
    logout_requested = Signal()

    def __init__(self, ctx: AppContext, username: str) -> None:
        super().__init__()
        self.ctx = ctx
        self.pool = WorkerPool()
        self._quitting = False
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(make_icon())
        self.resize(1180, 760)

        central = QWidget()
        self.setCentralWidget(central)
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(210)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(12, 18, 12, 14)
        brand = QLabel(APP_NAME)
        brand.setObjectName("title")
        who = QLabel(username)
        who.setObjectName("muted")
        sv.addWidget(brand)
        sv.addWidget(who)
        sv.addSpacing(14)

        self.stack = QStackedWidget()
        self.dashboard = DashboardPage(ctx, self.pool)
        self.imath = ImathPage(ctx, self.pool)
        self.settings_page = SettingsPage(ctx)
        group = QButtonGroup(self)
        group.setExclusive(True)
        for i, (label, page) in enumerate((("Dashboard", self.dashboard), ("iMath", self.imath),
                                           ("Settings", self.settings_page))):
            btn = QPushButton(label)
            btn.setObjectName("nav")
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            group.addButton(btn, i)
            sv.addWidget(btn)
            self.stack.addWidget(page)
        group.idClicked.connect(self.stack.setCurrentIndex)
        self._nav = group
        sv.addStretch(1)
        logout = QPushButton("Log out (lock)")
        logout.clicked.connect(self.logout_requested.emit)
        sv.addWidget(logout)

        row.addWidget(side)
        row.addWidget(self.stack, 1)

        # wiring
        self.settings_page.theme_changed.connect(self.apply_theme)
        self.settings_page.schedule_changed.connect(self.reschedule)
        self.settings_page.login_requested.connect(self._manual_login)
        self.settings_page.cache_cleared.connect(self._reload_all)
        self.settings_page.credentials_deleted.connect(self._reload_all)
        self.dashboard.data_changed.connect(self._after_sync)
        self.dashboard.synced.connect(self._on_synced)

        # tray
        self.tray: QSystemTrayIcon | None = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(make_icon(), self)
            self.tray.setToolTip(APP_NAME)
            menu = QMenu()
            show = QAction("Open", menu)
            show.triggered.connect(self.show_and_raise)
            sync = QAction("Sync now", menu)
            sync.triggered.connect(lambda: self.dashboard.start_sync(interactive=False))
            quit_ = QAction("Quit", menu)
            quit_.triggered.connect(self.quit_app)
            for a in (show, sync, quit_):
                menu.addAction(a)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(self._tray_activated)
            self._tray_menu = menu
            self.tray.show()

        self.sync_timer = QTimer(self)
        self.sync_timer.timeout.connect(lambda: self.dashboard.start_sync(interactive=False))
        self.notify_timer = QTimer(self)
        self.notify_timer.timeout.connect(self.check_notifications)
        self.notify_timer.start(NOTIFY_CHECK_MS)
        self.apply_theme(ctx.settings.theme)
        self.reschedule()
        QTimer.singleShot(1500, self.check_notifications)

    # ----------------------------------------------------------------- theme
    def apply_theme(self, theme: str) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(stylesheet(theme))
        self.dashboard.set_theme(theme)

    # -------------------------------------------------------------- scheduling
    def reschedule(self) -> None:
        s = self.ctx.settings
        self.sync_timer.stop()
        if s.auto_sync:
            self.sync_timer.start(s.sync_interval_minutes * 60 * 1000)

    # ----------------------------------------------------------- notifications
    def _after_sync(self) -> None:
        self.imath.reload()
        self.check_notifications()

    def _on_synced(self, outcomes) -> None:
        """Automatic syncs never open a login window; tell the user through the tray instead."""
        if self.tray is None:
            return
        for o in outcomes:
            if not o.ok and o.needs_manual_login:
                self.tray.showMessage(APP_NAME, f"{o.label} needs you to log in again (2-step verification or "
                                      "captcha). Open the app and use “Log in in a browser window”.",
                                      QSystemTrayIcon.MessageIcon.Warning, 10_000)

    def check_notifications(self) -> None:
        if not self.ctx.settings.notifications or self.tray is None:
            return
        items = notifier.due_soon(self.ctx.db.list_assignments())
        if not items:
            return
        title, body = notifier.format_notification(items)
        self.tray.showMessage(title, body, QSystemTrayIcon.MessageIcon.Information, 10_000)
        notifier.mark_announced(self.ctx.db, items)
        self.dashboard.reload()

    def _reload_all(self) -> None:
        self.dashboard.reload()
        self.imath.reload()

    def _manual_login(self, platform: str) -> None:
        self._nav.button(0).setChecked(True)
        self.stack.setCurrentIndex(0)
        self.dashboard.start_manual_login(platform)

    # --------------------------------------------------------------- lifecycle
    def _tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_and_raise()

    def show_and_raise(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def shutdown(self) -> None:
        """Stop timers/threads/tray. Used by quit and by logout."""
        self.sync_timer.stop()
        self.notify_timer.stop()
        self.pool.cancel_all_and_wait()
        if self.tray is not None:
            self.tray.hide()

    def quit_app(self) -> None:
        self._quitting = True
        self.shutdown()
        QApplication.quit()

    def lock(self) -> None:
        self._quitting = True
        self.shutdown()
        self.close()

    def closeEvent(self, event) -> None:
        if not self._quitting and self.tray is not None and self.ctx.settings.auto_sync:
            event.ignore()
            self.hide()
            self.tray.showMessage(APP_NAME, "Still running in the tray (auto-sync is on).",
                                  QSystemTrayIcon.MessageIcon.Information, 4000)
            return
        if not self._quitting:
            self._quitting = True
            self.shutdown()
            QApplication.quit()
        event.accept()
