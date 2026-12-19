"""Offscreen GUI smoke tests: widgets build, filter, and a failing sync shows a clear message (no network)."""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.constants import PLATFORM_IMATH, PLATFORM_MANAGEBAC  # noqa: E402
from app.context import AppContext  # noqa: E402
from app.credentials import SiteCredentials  # noqa: E402
from app.models import Assignment  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _pump(app, seconds: float, until=lambda: False) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        app.processEvents()
        time.sleep(0.02)


@pytest.fixture()
def window(qapp, memory_keyring, data_home):
    from app.gui.main_window import MainWindow
    ctx = AppContext.create()
    now = datetime.now(timezone.utc)
    ctx.db.replace_assignments(PLATFORM_MANAGEBAC, [
        Assignment(PLATFORM_MANAGEBAC, "1", "Essay draft", "English", now + timedelta(hours=5)),
        Assignment(PLATFORM_MANAGEBAC, "2", "Lab report", "Physics", now - timedelta(days=1)),
    ])
    ctx.db.replace_assignments(PLATFORM_IMATH, [
        Assignment(PLATFORM_IMATH, "9", "Quadratics", "Math", now + timedelta(days=3)),
    ])
    ctx.settings.notifications = False
    w = MainWindow(ctx, "tester")
    w.show()
    yield w
    w.quit_app = lambda: None
    w.shutdown()
    w.close()


def test_dashboard_filters(window, qapp):
    d = window.dashboard
    assert d.row_count() == 3
    assert "overdue" in d.headline.text() and "24 hours" in d.headline.text()
    d.search.setText("essay")
    assert d.row_count() == 1
    d.search.setText("")
    d.platform_buttons[PLATFORM_IMATH].click()
    assert d.row_count() == 1
    d.platform_buttons[""].click()
    d.subject_box.setCurrentIndex(d.subject_box.findData("Physics"))
    assert d.row_count() == 1


def test_clicking_a_row_shows_its_details(window, qapp):
    from app.gui.dashboard import HomeworkRow
    row = window.dashboard.findChildren(HomeworkRow)[0]
    assert not row.body.isVisibleTo(window)
    row.body.setVisible(True)
    assert row.body.isVisibleTo(window)


def test_rail_shows_each_account_state(window, qapp):
    cards = window.cards
    assert set(cards) == {PLATFORM_MANAGEBAC, PLATFORM_IMATH}
    assert "Not set up" in cards[PLATFORM_MANAGEBAC].state.text()
    window.ctx.credentials.set(PLATFORM_MANAGEBAC, SiteCredentials("a@b.c", "pw", "myschool"))
    window._refresh_cards()
    assert "Not synced" in cards[PLATFORM_MANAGEBAC].state.text()


def test_sync_without_accounts_gives_clear_message(window, qapp):
    d = window.dashboard
    d.start_sync()
    _pump(qapp, 10, lambda: not d.syncing)
    assert not d.syncing
    assert "No accounts are set up" in d.banner.text()


def test_sync_with_unconfigured_site_reports_todo_not_crash(window, qapp):
    window.ctx.credentials.set(PLATFORM_MANAGEBAC, SiteCredentials("a@b.c", "pw", "myschool"))
    d = window.dashboard
    d.start_sync()
    _pump(qapp, 20, lambda: not d.syncing)
    assert not d.syncing
    text = d.banner.text()
    assert "ManageBac" in text and "site_config.py" in text
    assert d.row_count() == 3                 # failed sync keeps the cached data


def test_settings_validation(window, qapp):
    from app.gui.settings_page import valid_subdomain
    assert valid_subdomain("my-school1") and not valid_subdomain("evil.com/x") and not valid_subdomain("-a")
    box = window.settings_page.boxes[PLATFORM_MANAGEBAC]
    box.subdomain.setText("bad.host")
    box.username.setText("a@b.c")
    box.password.setText("pw")
    box.save_btn.click()
    assert "subdomain" in box.message.text().lower()
    assert window.ctx.credentials.get(PLATFORM_MANAGEBAC) is None


def test_imath_settings_keep_a_separate_student_login(window, qapp):
    box = window.settings_page.boxes[PLATFORM_IMATH]
    box.username.setText("portal-user")
    box.password.setText("portal-pw")
    box.student_user.setText("kid")
    box.student_pass.setText("kid-pw")
    box.save_btn.click()
    creds = window.ctx.credentials.get(PLATFORM_IMATH)
    assert (creds.username, creds.password, creds.student_username, creds.student_password) == \
        ("portal-user", "portal-pw", "kid", "kid-pw")
    box.student_pass.setText("")
    box.student_user.setText("other")
    box.save_btn.click()                                   # new student name, no password to reuse -> refused
    assert window.ctx.credentials.get(PLATFORM_IMATH).student_username == "kid"
    assert "student password" in box.message.text().lower()


def test_icons_render_and_ico_file_is_valid(window, qapp):
    from pathlib import Path
    from app.gui.icons import _PATHS, app_icon, ui_icon
    assert not app_icon().isNull() and 256 in [s.width() for s in app_icon().availableSizes()]
    for name in _PATHS:
        pm = ui_icon(name, "#ffffff").pixmap(20, 20)
        assert not pm.isNull() and not pm.toImage().isNull()
        img = pm.toImage()
        assert any(img.pixelColor(x, y).alpha() > 0 for x in range(img.width()) for y in range(img.height())), name
    assert not window.windowIcon().isNull()
    assert not window.dashboard.sync_btn.icon().isNull()
    ico = (Path(__file__).resolve().parent.parent / "assets" / "unbeatable.ico").read_bytes()
    assert ico[:4] == b"\x00\x00\x01\x00" and ico[6 + 16 * 7:].startswith(b"\x89PNG")


def test_add_account_dialog_validates_logs_in_and_closes(window, qapp):
    from app.gui.add_account import AddAccountDialog
    from app.services.sync import SyncOutcome
    d = AddAccountDialog(window.ctx, window.pool, PLATFORM_MANAGEBAC)
    assert d.mb.isVisibleTo(d) and not d.im.isVisibleTo(d)
    d.mb_sub.setText("evil.com/x"); d.mb_user.setText("a@b.c"); d.mb_pass.setText("pw")
    d.login_btn.click()
    assert "subdomain" in d.message.text() and not d.busy
    d.site.setCurrentIndex(d.site.findData(PLATFORM_IMATH))
    assert d.im.isVisibleTo(d)
    d.im_user.setText("portal"); d.im_pass.setText("pw"); d.im_suser.setText("kid")
    d.login_btn.click()
    assert "both" in d.message.text() and not d.busy             # a student name without a password is refused

    calls = []
    def fake_verify(platform, creds, **kw):
        calls.append((platform, creds.student_username))
        return SyncOutcome(platform, False, "iMath: 2-step verification or a captcha is required", needs_manual_login=True)
    window.ctx.sync.verify_login = fake_verify
    d.im_spass.setText("kidpw")
    d.login_btn.click()
    _pump(qapp, 10, lambda: not d.busy)
    assert calls == [(PLATFORM_IMATH, "kid")] and d.browser_btn.isVisibleTo(d)
    assert window.ctx.credentials.get(PLATFORM_IMATH) is None     # nothing saved until a login worked

    window.ctx.sync.verify_login = lambda platform, creds, **kw: SyncOutcome(platform, True, "iMath: logged in — account added")
    d.login_btn.click()
    _pump(qapp, 10, lambda: d.added is not None)
    assert d.added == PLATFORM_IMATH and d.im_pass.text() == "" and d._creds is None


def test_rail_add_account_button_exists(window, qapp):
    assert window._add_btn.text() == "Add account"
