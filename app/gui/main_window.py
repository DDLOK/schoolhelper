"""Main window: a left rail (accounts, navigation) and the pages, plus tray icon, auto-sync and 24-hour reminders."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QMenu, QPushButton, QStackedWidget,
    QSystemTrayIcon, QVBoxLayout, QWidget,
)

from app.constants import ALL_PLATFORMS, APP_NAME, PLATFORM_LABELS
from app.context import AppContext
from app.errors import MANUAL_LOGIN_PHRASE, KeyringUnavailable
from app.gui.add_account import AddAccountDialog
from app.gui.dashboard import DashboardPage
from app.gui.icons import app_icon, ui_icon
from app.gui.settings_page import SettingsPage
from app.gui.theme import palette, stylesheet
from app.gui.workers import WorkerPool
from app.services import notifier

NOTIFY_CHECK_MS = 5 * 60 * 1000


def make_icon() -> QIcon:
    return app_icon()


class AccountCard(QFrame):
    """One line per site in the rail: is it set up, did the last sync work, and the one action that fixes it."""

    action = Signal(str, str)        # platform, "add" | "settings" | "login"

    def __init__(self, platform: str) -> None:
        super().__init__()
        self.platform = platform
        self._kind = "settings"
        self.setObjectName("account")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(2)
        top = QHBoxLayout()
        self.dot = QLabel("●")
        self.dot.setObjectName("dot")
        name = QLabel(PLATFORM_LABELS[platform])
        name.setObjectName("accountName")
        top.addWidget(self.dot)
        top.addWidget(name, 1)
        lay.addLayout(top)
        self.state = QLabel("")
        self.state.setObjectName("muted")
        self.state.setWordWrap(True)
        lay.addWidget(self.state)
        self.button = QPushButton("")
        self.button.setObjectName("link")
        self.button.clicked.connect(lambda: self.action.emit(self.platform, self._kind))
        lay.addWidget(self.button)

    def refresh(self, ctx: AppContext) -> None:
        try:
            creds = ctx.credentials.get(self.platform)
        except KeyringUnavailable:
            return self._show("bad", "Credential Manager unavailable", "", "")
        st = ctx.db.get_sync_state(self.platform)
        if creds is None:
            self._show("off", "Not set up", "Add account", "add")
        elif st is None:
            self._show("off", "Ready. Not synced yet.", "", "")
        elif st["ok"]:
            when = datetime.fromisoformat(st["last_success_at"]).astimezone().strftime("%H:%M") if st["last_success_at"] else ""
            self._show("ok", f"Synced {when}".strip(), "", "")
        elif MANUAL_LOGIN_PHRASE in st["message"]:
            self._show("warn", "Needs you to log in", "Log in…", "login", st["message"])
        else:
            self._show("bad", "Last sync failed", "See settings", "settings", st["message"])

    def _show(self, state: str, text: str, button: str, kind: str, tooltip: str = "") -> None:
        self.dot.setProperty("state", state)
        self.dot.style().unpolish(self.dot)
        self.dot.style().polish(self.dot)
        self.state.setText(text)
        self.setToolTip(tooltip)
        self._kind = kind or "settings"
        self.button.setText(button)
        self.button.setVisible(bool(button))


class MainWindow(QMainWindow):
    logout_requested = Signal()

    def __init__(self, ctx: AppContext, username: str) -> None:
        super().__init__()
        self.ctx = ctx
        self.pool = WorkerPool()
        self._quitting = False
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(make_icon())
        self.resize(1120, 740)
        self.setMinimumSize(860, 560)

        central = QWidget()
        self.setCentralWidget(central)
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(230)
        rv = QVBoxLayout(rail)
        rv.setContentsMargins(16, 22, 16, 16)
        rv.setSpacing(8)
        brand = QLabel(APP_NAME)
        brand.setObjectName("brand")
        who = QLabel(f"Signed in as {username}")
        who.setObjectName("muted")
        rv.addWidget(brand)
        rv.addWidget(who)
        rv.addSpacing(14)

        self.cards: dict[str, AccountCard] = {}
        for p in ALL_PLATFORMS:
            card = AccountCard(p)
            card.action.connect(self._card_action)
            self.cards[p] = card
            rv.addWidget(card)
        add = QPushButton("Add account")
        add.setObjectName("primary")
        add.clicked.connect(lambda: self.open_add_account())
        self._add_btn = add
        rv.addWidget(add)
        rv.addSpacing(10)

        self.stack = QStackedWidget()
        self.dashboard = DashboardPage(ctx, self.pool)
        self.settings_page = SettingsPage(ctx)
        group = QButtonGroup(self)
        group.setExclusive(True)
        self._nav_icons = {}
        for i, (label, icon_name, page) in enumerate((("Homework", "homework", self.dashboard),
                                                      ("Settings", "settings", self.settings_page))):
            btn = QPushButton(label)
            self._nav_icons[btn] = icon_name
            btn.setObjectName("nav")
            btn.setCheckable(True)
            btn.setChecked(i == 0)
            group.addButton(btn, i)
            rv.addWidget(btn)
            self.stack.addWidget(page)
        group.idClicked.connect(self.stack.setCurrentIndex)
        self._nav = group
        rv.addStretch(1)
        lock = QPushButton("Log out and lock")
        self._lock_btn = lock
        lock.clicked.connect(self.logout_requested.emit)
        rv.addWidget(lock)

        row.addWidget(rail)
        row.addWidget(self.stack, 1)

        self.settings_page.theme_changed.connect(self.apply_theme)
        self.settings_page.schedule_changed.connect(self.reschedule)
        self.settings_page.login_requested.connect(self._manual_login)
        self.settings_page.add_account_requested.connect(self.open_add_account)
        self.settings_page.cache_cleared.connect(self._reload_all)
        self.settings_page.credentials_deleted.connect(self._reload_all)
        self.settings_page.accounts_changed.connect(self._refresh_cards)
        self.dashboard.data_changed.connect(self._after_sync)
        self.dashboard.synced.connect(self._on_synced)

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
        self._refresh_cards()
        QTimer.singleShot(1500, self.check_notifications)

    # ----------------------------------------------------------------- theme
    def apply_theme(self, theme: str) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(stylesheet(theme))
        color = palette(theme)["text"]
        self._add_btn.setIcon(ui_icon("accounts", "#ffffff"))
        for btn, name in self._nav_icons.items():
            btn.setIcon(ui_icon(name, color))
        self._lock_btn.setIcon(ui_icon("lock", color))
        self.dashboard.set_icons(color)
        self.dashboard.set_theme(theme)

    # -------------------------------------------------------------- scheduling
    def reschedule(self) -> None:
        s = self.ctx.settings
        self.sync_timer.stop()
        if s.auto_sync:
            self.sync_timer.start(s.sync_interval_minutes * 60 * 1000)

    # ------------------------------------------------------------------ rail
    def _refresh_cards(self) -> None:
        for card in self.cards.values():
            card.refresh(self.ctx)

    def _card_action(self, platform: str, kind: str) -> None:
        if kind == "login":
            self._manual_login(platform)
        elif kind == "add":
            self.open_add_account(platform)
        else:
            self._nav.button(1).setChecked(True)
            self.stack.setCurrentIndex(1)

    # ----------------------------------------------------------- notifications
    def _after_sync(self) -> None:
        self._refresh_cards()
        self.check_notifications()

    def _on_synced(self, outcomes) -> None:
        """Automatic syncs never open a login window; tell the user through the tray instead."""
        if self.tray is None:
            return
        for o in outcomes:
            if not o.ok and o.needs_manual_login:
                self.tray.showMessage(APP_NAME, f"{o.label} needs you to log in again (2-step verification or "
                                      "captcha). Open the app and press “Log in…”.",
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
        self._refresh_cards()

    def open_add_account(self, platform: str | None = None) -> None:
        """The Add account window logs in on the spot; when it worked, check that account's homework right away."""
        dialog = AddAccountDialog(self.ctx, self.pool, platform, self)
        dialog.exec()
        if dialog.added:
            self.settings_page.reload_accounts()
            self._refresh_cards()
            self.dashboard.start_sync(interactive=False)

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
