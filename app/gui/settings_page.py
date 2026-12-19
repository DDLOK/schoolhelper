"""Settings: accounts (stored in Windows Credential Manager), sync, notifications, theme, data wipe."""

from __future__ import annotations

import re

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from app.constants import APP_NAME, PLATFORM_IMATH, PLATFORM_LABELS, PLATFORM_MANAGEBAC
from app.context import AppContext
from app.credentials import SiteCredentials
from app.errors import KeyringUnavailable
from app.settings import MAX_SYNC_MINUTES, MIN_SYNC_MINUTES

# The subdomain becomes part of a host name, so only a plain DNS label is accepted.
_SUBDOMAIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


def valid_subdomain(value: str) -> bool:
    return bool(_SUBDOMAIN.fullmatch(value))


class AccountBox(QGroupBox):
    login_requested = Signal(str)
    changed = Signal()

    def __init__(self, ctx: AppContext, platform: str) -> None:
        super().__init__(PLATFORM_LABELS[platform])
        self.ctx = ctx
        self.platform = platform
        form = QFormLayout()
        self.subdomain = QLineEdit()
        self.username = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        if platform == PLATFORM_MANAGEBAC:
            self.subdomain.setPlaceholderText("school subdomain (the part before the first dot)")
            form.addRow("School subdomain", self.subdomain)
            self.username.setPlaceholderText("e-mail")
            form.addRow("E-mail", self.username)
        else:
            self.username.setPlaceholderText("portal username")
            form.addRow("Portal username", self.username)
        form.addRow("Portal password" if platform == PLATFORM_IMATH else "Password", self.password)
        self.student_user = QLineEdit()
        self.student_pass = QLineEdit()
        self.student_pass.setEchoMode(QLineEdit.EchoMode.Password)
        if platform == PLATFORM_IMATH:
            self.student_user.setPlaceholderText("student username")
            form.addRow("Student username", self.student_user)
            form.addRow("Student password", self.student_pass)

        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.save_btn = QPushButton("Save")
        self.save_btn.setObjectName("primary")
        self.remove_btn = QPushButton("Remove")
        self.browser_btn = QPushButton("Log in in a browser window…")  # MANUAL_LOGIN_PHRASE
        self.browser_btn.setToolTip("For 2-step verification / captcha: finish logging in by hand; the session is "
                                    "then reused (encrypted).")
        row = QHBoxLayout()
        for b in (self.save_btn, self.remove_btn, self.browser_btn):
            row.addWidget(b)
        row.addStretch(1)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(row)
        lay.addWidget(self.message)

        self.save_btn.clicked.connect(self._save)
        self.remove_btn.clicked.connect(self._remove)
        self.browser_btn.clicked.connect(lambda: self.login_requested.emit(self.platform))
        self.load()

    def load(self) -> None:
        try:
            creds = self.ctx.credentials.get(self.platform)
        except KeyringUnavailable as exc:
            self._say(str(exc), error=True)
            return
        self.password.clear()
        self.student_pass.clear()
        if creds:
            self.username.setText(creds.username)
            self.subdomain.setText(creds.subdomain)
            self.student_user.setText(creds.student_username)
            self.password.setPlaceholderText("saved — leave empty to keep it")
            self.student_pass.setPlaceholderText("saved — leave empty to keep it" if creds.student_password else "student password")
            self._say("Saved in Windows Credential Manager.")
        else:
            self.username.clear()
            self.subdomain.clear()
            self.student_user.clear()
            self.password.setPlaceholderText("password")
            self.student_pass.setPlaceholderText("student password")
            self._say("Not set up.")

    def _say(self, text: str, error: bool = False) -> None:
        self.message.setObjectName("error" if error else "muted")
        self.message.setStyleSheet("")          # force re-polish after objectName change
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.setText(text)

    def _save(self) -> None:
        user = self.username.text().strip()
        sub = self.subdomain.text().strip() if self.platform == PLATFORM_MANAGEBAC else ""
        if not user:
            return self._say("Please enter the username / e-mail.", error=True)
        if self.platform == PLATFORM_MANAGEBAC and not valid_subdomain(sub):
            return self._say("The school subdomain may only contain letters, digits and hyphens (no dots or slashes).",
                             error=True)
        try:
            existing = self.ctx.credentials.get(self.platform)
            pw = self.password.text() or (existing.password if existing else "")
            if not pw:
                return self._say("Please enter the password.", error=True)
            s_user = self.student_user.text().strip() if self.platform == PLATFORM_IMATH else ""
            same_student = existing is not None and existing.student_username == s_user
            s_pass = (self.student_pass.text() or (existing.student_password if same_student else "")) if s_user else ""
            if self.platform == PLATFORM_IMATH and s_user and not s_pass:
                return self._say("Please enter the student password too, or clear the student username.", error=True)
            self.ctx.credentials.set(self.platform, SiteCredentials(user, pw, sub, s_user, s_pass))
            # A different account must not reuse the previous account's cookies.
            if (existing is None or existing.username != user or existing.subdomain != sub
                    or existing.student_username != s_user):
                self.ctx.sessions.delete(self.platform)
        except KeyringUnavailable as exc:
            return self._say(str(exc), error=True)
        self.load()
        self._say("Saved in Windows Credential Manager.")
        self.changed.emit()

    def _remove(self) -> None:
        try:
            self.ctx.credentials.delete(self.platform)
        except KeyringUnavailable as exc:
            return self._say(str(exc), error=True)
        self.ctx.sessions.delete(self.platform)
        self.load()
        self.changed.emit()


class SettingsPage(QWidget):
    theme_changed = Signal(str)
    schedule_changed = Signal()
    login_requested = Signal(str)
    cache_cleared = Signal()
    credentials_deleted = Signal()
    accounts_changed = Signal()
    add_account_requested = Signal()

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        title = QLabel("Settings")
        title.setObjectName("title")
        add = QPushButton("Add account…")
        add.setObjectName("primary")
        add.setToolTip("Enter your details and log in right away")
        add.clicked.connect(lambda: self.add_account_requested.emit())
        head = QHBoxLayout()
        head.addWidget(title, 1)
        head.addWidget(add)
        outer.addLayout(head)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll, 1)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setSpacing(14)

        self.boxes = {p: AccountBox(ctx, p) for p in (PLATFORM_MANAGEBAC, PLATFORM_IMATH)}
        for box in self.boxes.values():
            box.login_requested.connect(self.login_requested)
            box.changed.connect(self.accounts_changed)
            lay.addWidget(box)

        sync = QGroupBox("Sync and notifications")
        sf = QFormLayout(sync)
        self.auto_sync = QCheckBox("Sync automatically")
        self.interval = QSpinBox()
        self.interval.setRange(MIN_SYNC_MINUTES, MAX_SYNC_MINUTES)
        self.interval.setSuffix(" min")
        self.interval.setMaximumWidth(110)
        self.notifications = QCheckBox("Tray notification when something is due within 24 hours")
        sf.addRow(self.auto_sync)
        sf.addRow("Every", self.interval)
        sf.addRow(self.notifications)
        lay.addWidget(sync)

        look = QGroupBox("Appearance")
        lf = QFormLayout(look)
        self.theme = QComboBox()
        self.theme.addItem("Dark", "dark")
        self.theme.addItem("Light", "light")
        lf.addRow("Theme", self.theme)
        lay.addWidget(look)

        data = QGroupBox("Data")
        dv = QVBoxLayout(data)
        hint = QLabel(f"{APP_NAME} keeps a local copy of your homework list so the dashboard works "
                      "offline. Site passwords are never stored in the cache.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        dv.addWidget(hint)
        row = QHBoxLayout()
        self.clear_btn = QPushButton("Clear cache")
        self.wipe_btn = QPushButton("Delete all saved credentials")
        self.wipe_btn.setObjectName("danger")
        row.addWidget(self.clear_btn)
        row.addWidget(self.wipe_btn)
        row.addStretch(1)
        dv.addLayout(row)
        self.data_message = QLabel("")
        self.data_message.setObjectName("muted")
        dv.addWidget(self.data_message)
        lay.addWidget(data)
        lay.addStretch(1)

        s = ctx.settings
        self.auto_sync.setChecked(s.auto_sync)
        self.interval.setValue(s.sync_interval_minutes)
        self.notifications.setChecked(s.notifications)
        self.theme.setCurrentIndex(max(0, self.theme.findData(s.theme)))
        self.interval.setEnabled(self.auto_sync.isChecked())

        self.auto_sync.toggled.connect(self._sync_changed)
        self.interval.valueChanged.connect(self._sync_changed)
        self.notifications.toggled.connect(self._notif_changed)
        self.theme.currentIndexChanged.connect(self._theme_changed)
        self.clear_btn.clicked.connect(self._clear_cache)
        self.wipe_btn.clicked.connect(self._wipe)

    def reload_accounts(self) -> None:
        for box in self.boxes.values():
            box.load()

    def _sync_changed(self) -> None:
        self.interval.setEnabled(self.auto_sync.isChecked())
        self.ctx.settings.auto_sync = self.auto_sync.isChecked()
        self.ctx.settings.sync_interval_minutes = self.interval.value()
        self.schedule_changed.emit()

    def _notif_changed(self, on: bool) -> None:
        self.ctx.settings.notifications = on

    def _theme_changed(self) -> None:
        theme = self.theme.currentData()
        self.ctx.settings.theme = theme
        self.theme_changed.emit(theme)

    def _clear_cache(self) -> None:
        if QMessageBox.question(self, "Clear cache", "Delete all cached homework? Your accounts and settings stay.") != QMessageBox.StandardButton.Yes:
            return
        self.ctx.db.clear_cache()
        self.data_message.setText("Cache cleared.")
        self.cache_cleared.emit()

    def _wipe(self) -> None:
        if QMessageBox.warning(
            self, "Delete all saved credentials",
            "This removes the ManageBac and iMath logins, the saved browser sessions and the “remember me” token "
            "from this computer. You will have to enter them again.\n\nContinue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            self.ctx.credentials.delete_all()
        except KeyringUnavailable as exc:
            self.data_message.setText(str(exc))
            return
        self.ctx.sessions.delete_all()
        self.ctx.db.set_remember_digest(None)
        self.ctx.settings.remember_me = False
        for box in self.boxes.values():
            box.load()
        self.data_message.setText("All saved credentials were deleted.")
        self.credentials_deleted.emit()
        self.accounts_changed.emit()
