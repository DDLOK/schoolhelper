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
from app.models import Assignment, ImathProblem  # noqa: E402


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
    ctx.db.replace_problems("imath:9", [ImathProblem("imath:9", 1, "Solve x^2 - 5x + 6 = 0", "p1")])
    ctx.settings.notifications = False
    w = MainWindow(ctx, "tester")
    w.show()
    yield w
    w.quit_app = lambda: None
    w.shutdown()
    w.close()


def test_dashboard_filters(window, qapp):
    d = window.dashboard
    assert d.model.rowCount() == 3 and d.proxy.rowCount() == 3
    d.search.setText("essay")
    assert d.proxy.rowCount() == 1
    d.search.setText("")
    d.platform_box.setCurrentIndex(d.platform_box.findData(PLATFORM_IMATH))
    assert d.proxy.rowCount() == 1
    d.platform_box.setCurrentIndex(0)
    d.subject_box.setCurrentIndex(d.subject_box.findData("Physics"))
    assert d.proxy.rowCount() == 1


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
    assert d.model.rowCount() == 3            # failed sync keeps the cached data


def test_imath_solve_and_check(window, qapp):
    page = window.imath
    page.list.setCurrentRow(1)                # the cached problem
    assert "x^2" in page.current_problem()
    page.solve_btn.click()
    _pump(qapp, 40, lambda: "Answer" in page.output.toPlainText())
    assert "x = 2" in page.output.toPlainText() and "x = 3" in page.output.toPlainText()
    page.answer.setText("x = 2 or x = 3")
    page.check_btn.click()
    _pump(qapp, 40, lambda: "orrect" in page.output.toPlainText())
    assert "orrect" in page.output.toPlainText()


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
