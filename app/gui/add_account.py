"""The "Add account" window: enter the details, press Log in, and the app logs in right there.

The details are saved to Windows Credential Manager only after the site accepted them. They are typed only on the
site's own login pages (never anywhere else). A 2-step verification or captcha is finished by hand in a visible browser.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from app.constants import ALL_PLATFORMS, PLATFORM_IMATH, PLATFORM_LABELS, PLATFORM_MANAGEBAC
from app.context import AppContext
from app.credentials import SiteCredentials
from app.errors import KeyringUnavailable
from app.gui.settings_page import valid_subdomain
from app.gui.workers import Worker, WorkerPool
from app.services.sync import SyncOutcome


def _password() -> QLineEdit:
    box = QLineEdit()
    box.setEchoMode(QLineEdit.EchoMode.Password)
    return box


class AddAccountDialog(QDialog):
    def __init__(self, ctx: AppContext, pool: WorkerPool, platform: Optional[str] = None, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.pool = pool
        self.added: Optional[str] = None          # the platform that was added, once the login worked
        self._worker: Optional[Worker] = None
        self._creds: Optional[SiteCredentials] = None
        self.setWindowTitle("Add account")
        self.setModal(True)
        self.setMinimumWidth(460)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(10)
        title = QLabel("Add account")
        title.setObjectName("title")
        hint = QLabel("Enter your details and press Log in. They are only typed on the site's own login page and "
                      "are kept in Windows Credential Manager after the login works.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(title)
        lay.addWidget(hint)

        self.site = QComboBox()
        for p in ALL_PLATFORMS:
            self.site.addItem(PLATFORM_LABELS[p], p)
        lay.addWidget(self.site)

        self.mb = QWidget()
        mf = QFormLayout(self.mb)
        mf.setContentsMargins(0, 0, 0, 0)
        self.mb_sub, self.mb_user, self.mb_pass = QLineEdit(), QLineEdit(), _password()
        self.mb_sub.setPlaceholderText("the part before .managebac.com")
        mf.addRow("School subdomain", self.mb_sub)
        mf.addRow("E-mail", self.mb_user)
        mf.addRow("Password", self.mb_pass)

        self.im = QWidget()
        imf = QFormLayout(self.im)
        imf.setContentsMargins(0, 0, 0, 0)
        self.im_user, self.im_pass, self.im_suser, self.im_spass = QLineEdit(), _password(), QLineEdit(), _password()
        imf.addRow("Portal username", self.im_user)
        imf.addRow("Portal password", self.im_pass)
        imf.addRow("Student username", self.im_suser)
        imf.addRow("Student password", self.im_spass)
        lay.addWidget(self.mb)
        lay.addWidget(self.im)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        lay.addWidget(self.progress)
        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.message)

        row = QHBoxLayout()
        self.login_btn = QPushButton("Log in")
        self.login_btn.setObjectName("primary")
        self.login_btn.setDefault(True)
        self.browser_btn = QPushButton("Log in in a browser window")
        self.browser_btn.hide()
        self.save_btn = QPushButton("Save without logging in")
        self.save_btn.hide()
        self.cancel_btn = QPushButton("Cancel")
        row.addWidget(self.login_btn)
        row.addWidget(self.browser_btn)
        row.addWidget(self.save_btn)
        row.addStretch(1)
        row.addWidget(self.cancel_btn)
        lay.addLayout(row)

        self.site.currentIndexChanged.connect(self._site_changed)
        self.login_btn.clicked.connect(self._log_in)
        self.browser_btn.clicked.connect(self._browser_login)
        self.save_btn.clicked.connect(self._save_only)
        self.cancel_btn.clicked.connect(self.reject)
        if platform:
            self.site.setCurrentIndex(max(0, self.site.findData(platform)))
        self._site_changed()

    # ---------------------------------------------------------------- helpers
    @property
    def platform(self) -> str:
        return self.site.currentData()

    @property
    def busy(self) -> bool:
        return self._worker is not None

    def _site_changed(self) -> None:
        self.mb.setVisible(self.platform == PLATFORM_MANAGEBAC)
        self.im.setVisible(self.platform == PLATFORM_IMATH)
        self._say("")
        self.browser_btn.hide()
        self.save_btn.hide()
        self.adjustSize()

    def _say(self, text: str, error: bool = False) -> None:
        self.message.setObjectName("error" if error else "muted")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.setText(text)

    def _set_busy(self, busy: bool) -> None:
        self.progress.setVisible(busy)
        for w in (self.login_btn, self.browser_btn, self.save_btn, self.site, self.mb, self.im):
            w.setEnabled(not busy)

    def read_credentials(self) -> Optional[SiteCredentials]:
        """Validate the form. Returns None (and says why) when something is missing."""
        if self.platform == PLATFORM_MANAGEBAC:
            sub, user, pw = self.mb_sub.text().strip(), self.mb_user.text().strip(), self.mb_pass.text()
            if not valid_subdomain(sub):
                self._say("The school subdomain may only contain letters, digits and hyphens (no dots or slashes).", True)
            elif not user:
                self._say("Please enter your e-mail.", True)
            elif not pw:
                self._say("Please enter your password.", True)
            else:
                return SiteCredentials(user, pw, sub)
            return None
        user, pw = self.im_user.text().strip(), self.im_pass.text()
        s_user, s_pw = self.im_suser.text().strip(), self.im_spass.text()
        if not user or not pw:
            self._say("Please enter the portal username and password.", True)
        elif bool(s_user) != bool(s_pw):
            self._say("Enter both the student username and the student password, or leave both empty.", True)
        else:
            return SiteCredentials(user, pw, "", s_user, s_pw)
        return None

    # ---------------------------------------------------------------- actions
    def _start(self, job, done) -> None:
        self._set_busy(True)
        w = Worker(job)
        w.progress.connect(lambda m: self._say(m))
        w.succeeded.connect(done)
        w.failed.connect(lambda m: done(SyncOutcome(self.platform, False, m)))
        self._worker = self.pool.start(w)

    def _log_in(self) -> None:
        creds = self.read_credentials()
        if creds is None or self.busy:
            return
        self._creds = creds
        platform, sync = self.platform, self.ctx.sync
        self.browser_btn.hide()
        self.save_btn.hide()
        self._start(lambda progress, cancelled: sync.verify_login(platform, creds, progress=progress,
                                                                  should_cancel=cancelled), self._login_done)

    def _login_done(self, out: SyncOutcome) -> None:
        self._worker = None
        self._set_busy(False)
        if out.ok:
            return self._finish(out.message)
        self._say(out.message, error=True)
        self.browser_btn.setVisible(out.needs_manual_login)
        # Not configured yet: the login cannot be tried, but the details can still be kept for later.
        self.save_btn.setVisible("site_config.py" in out.message)

    def _browser_login(self) -> None:
        """2-step verification / captcha: save the details, then let the user finish by hand in a visible window."""
        creds = self._creds or self.read_credentials()
        if creds is None or self.busy:
            return
        try:
            self.ctx.credentials.set(self.platform, creds)
        except KeyringUnavailable as exc:
            return self._say(str(exc), True)
        platform, sync = self.platform, self.ctx.sync
        self.browser_btn.hide()
        self._start(lambda progress, cancelled: sync.manual_login(platform, should_cancel=cancelled, progress=progress),
                    self._browser_done)

    def _browser_done(self, out: SyncOutcome) -> None:
        self._worker = None
        self._set_busy(False)
        if out.ok:
            return self._finish(out.message)
        self._say(out.message, error=True)
        self.browser_btn.show()

    def _save_only(self) -> None:
        creds = self._creds or self.read_credentials()
        if creds is None:
            return
        try:
            self.ctx.credentials.set(self.platform, creds)
        except KeyringUnavailable as exc:
            return self._say(str(exc), True)
        self._finish(f"{PLATFORM_LABELS[self.platform]}: saved. It has not been tried yet because the site is not "
                     "configured.")

    def _finish(self, message: str) -> None:
        self.added = self.platform
        for box in (self.mb_pass, self.im_pass, self.im_spass):
            box.clear()
        self._creds = None
        self._say(message)
        self.accept()

    def reject(self) -> None:
        self._creds = None
        if self._worker is not None:                  # stop the login first; close when the thread is done
            self._worker.cancel()
            self._say("Cancelling…")
            self._worker.finished.connect(lambda: QDialog.reject(self))
            return
        QDialog.reject(self)
