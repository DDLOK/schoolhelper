"""Create-profile and unlock dialogs (the local master password; never sent anywhere)."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QLabel, QLineEdit, QPushButton, QVBoxLayout,
)

from app import security
from app.constants import APP_NAME


class _BaseDialog(QDialog):
    def __init__(self, title: str, subtitle: str):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — {title}")
        self.setModal(True)
        self.setMinimumWidth(380)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(28, 24, 28, 24)
        self.layout_.setSpacing(10)
        head = QLabel(APP_NAME)
        head.setObjectName("title")
        self.layout_.addWidget(head)
        sub = QLabel(subtitle)
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        self.layout_.addWidget(sub)
        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.setWordWrap(True)

    @staticmethod
    def _password_field(placeholder: str) -> QLineEdit:
        e = QLineEdit()
        e.setEchoMode(QLineEdit.EchoMode.Password)
        e.setPlaceholderText(placeholder)
        return e

    def _show_error(self, text: str) -> None:
        self.error.setText(text)


class CreateProfileDialog(_BaseDialog):
    def __init__(self) -> None:
        super().__init__("Create profile", "First run: create a local profile. The master password only protects "
                                           "this app on this computer and is stored as a salted hash.")
        self.username = QLineEdit()
        self.username.setPlaceholderText("Your name")
        self.password = self._password_field("Master password (min. 8 characters)")
        self.confirm = self._password_field("Repeat master password")
        self.remember = QCheckBox("Remember me on this computer")
        for w in (self.username, self.password, self.confirm, self.remember, self.error):
            self.layout_.addWidget(w)
        buttons = QDialogButtonBox()
        ok = QPushButton("Create profile")
        ok.setObjectName("primary")
        ok.setDefault(True)
        buttons.addButton(ok, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QPushButton("Quit"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._submit)
        buttons.rejected.connect(self.reject)
        self.layout_.addWidget(buttons)

    def _submit(self) -> None:
        name = self.username.text().strip()
        if not name:
            return self._show_error("Please enter a name.")
        problem = security.password_problem(self.password.text())
        if problem:
            return self._show_error(problem)
        if self.password.text() != self.confirm.text():
            return self._show_error("The two passwords do not match.")
        self.accept()

    def values(self) -> tuple[str, str, bool]:
        return self.username.text().strip(), self.password.text(), self.remember.isChecked()


class UnlockDialog(_BaseDialog):
    def __init__(self, username: str, verify: Callable[[str], bool], remember_default: bool = False) -> None:
        super().__init__("Unlock", f"Welcome back, {username}. Enter your master password to unlock.")
        self._verify = verify
        self.password = self._password_field("Master password")
        self.remember = QCheckBox("Remember me on this computer")
        self.remember.setChecked(remember_default)
        for w in (self.password, self.remember, self.error):
            self.layout_.addWidget(w)
        buttons = QDialogButtonBox()
        ok = QPushButton("Unlock")
        ok.setObjectName("primary")
        ok.setDefault(True)
        buttons.addButton(ok, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QPushButton("Quit"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._submit)
        buttons.rejected.connect(self.reject)
        self.layout_.addWidget(buttons)
        self.password.setFocus()

    def _submit(self) -> None:
        if self._verify(self.password.text()):
            self.accept()
            return
        self.password.clear()
        self._show_error("Wrong master password.")
        self.password.setFocus()

    def remember_me(self) -> bool:
        return self.remember.isChecked()
