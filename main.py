"""UNBEATABLE entry point:  python main.py"""

from __future__ import annotations

import sys


def run() -> int:
    from PySide6.QtWidgets import QApplication, QMessageBox

    from app import security
    from app.constants import APP_NAME
    from app.context import AppContext
    from app.errors import KeyringUnavailable
    from app.gui.auth import CreateProfileDialog, UnlockDialog
    from app.gui.main_window import MainWindow, make_icon
    from app.gui.theme import stylesheet
    from app.logging_setup import setup_logging

    setup_logging()
    if sys.platform == "win32":     # so the taskbar groups the window under our icon, not python.exe's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{APP_NAME}.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)   # the tray / lock flow manages quitting explicitly
    app.setWindowIcon(make_icon())

    try:
        ctx = AppContext.create()
    except Exception as exc:  # database could not be opened
        QMessageBox.critical(None, APP_NAME, f"Could not open the local database:\n{exc}")
        return 1
    app.setStyleSheet(stylesheet(ctx.settings.theme))

    state: dict = {"window": None}

    def authenticate() -> str | None:
        """Returns the username once unlocked, or None if the user quit."""
        if not ctx.db.has_profile():
            dlg = CreateProfileDialog()
            if dlg.exec() != dlg.DialogCode.Accepted:
                return None
            name, password, remember = dlg.values()
            ctx.db.create_profile(name, security.hash_password(password))
            _apply_remember(remember)
            return name
        profile = ctx.db.get_profile()
        if ctx.settings.remember_me and _remembered(profile):
            return profile["username"]
        stored = profile["password_hash"]

        def verify(pw: str) -> bool:
            ok = security.verify_password(stored, pw)
            if ok and security.needs_rehash(stored):
                ctx.db.set_password_hash(security.hash_password(pw))
            return ok

        dlg = UnlockDialog(profile["username"], verify, ctx.settings.remember_me)
        if dlg.exec() != dlg.DialogCode.Accepted:
            return None
        _apply_remember(dlg.remember_me())
        return profile["username"]

    def _remembered(profile: dict) -> bool:
        try:
            token = ctx.credentials.get_remember_token()
        except KeyringUnavailable:
            return False
        digest = profile.get("remember_digest")
        return bool(token and digest and security.tokens_match(token, digest))

    def _apply_remember(remember: bool) -> None:
        try:
            if remember:
                token = security.new_token()
                ctx.credentials.set_remember_token(token)
                ctx.db.set_remember_digest(security.token_digest(token))
            else:
                ctx.credentials.delete_remember_token()
                ctx.db.set_remember_digest(None)
            ctx.settings.remember_me = remember
        except KeyringUnavailable:
            ctx.settings.remember_me = False
            ctx.db.set_remember_digest(None)

    def open_window() -> bool:
        name = authenticate()
        if name is None:
            return False
        win = MainWindow(ctx, name)
        win.logout_requested.connect(logout)
        state["window"] = win
        win.show()
        return True

    def logout() -> None:
        win = state["window"]
        state["window"] = None
        # Logging out forgets "remember me": the next start asks for the master password.
        try:
            ctx.credentials.delete_remember_token()
        except KeyringUnavailable:
            pass
        ctx.db.set_remember_digest(None)
        ctx.settings.remember_me = False
        if win is not None:
            win.lock()
            win.deleteLater()
        if not open_window():
            app.quit()

    if not open_window():
        return 0
    code = app.exec()
    return code


if __name__ == "__main__":
    sys.exit(run())
