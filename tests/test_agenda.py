"""Pure grouping/summary logic behind the dashboard (no Qt, no network)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.constants import PLATFORM_MANAGEBAC, STATUS_DONE, STATUS_NOT_STARTED
from app.models import Assignment
from app.services.agenda import group_assignments, relative_due, summary_text
from app.site_config import IMATH, LoginConfig, StudentStepConfig, missing_for_login

NOW = datetime(2030, 5, 5, 8, 0, tzinfo=timezone.utc)


def _a(ext, due, status=STATUS_NOT_STARTED, title=None):
    return Assignment(PLATFORM_MANAGEBAC, ext, title or f"HW {ext}", "Math", due, status)


def test_groups_are_overdue_first_then_days_then_later_none_done():
    items = [
        _a("late", NOW - timedelta(days=2)),
        _a("soon", NOW + timedelta(hours=3)),
        _a("week", NOW + timedelta(days=3)),
        _a("far", NOW + timedelta(days=30)),
        _a("nodate", None),
        _a("done", NOW + timedelta(days=1), STATUS_DONE),
    ]
    groups = group_assignments(items, NOW, show_done=True)
    keys = [g.key for g in groups]
    assert keys[0] == "overdue" and keys[-3:] == ["later", "none", "done"]
    assert [a.external_id for a in groups[0].items] == ["late"]
    assert [g.key for g in groups].count("day") == 2
    assert [a.external_id for g in groups if g.key == "done" for a in g.items] == ["done"]


def test_done_work_is_hidden_unless_asked_for():
    groups = group_assignments([_a("d", NOW + timedelta(hours=1), STATUS_DONE)], NOW)
    assert groups == []


def test_summary_headline():
    assert summary_text([], NOW) == "No homework yet"
    assert summary_text([_a("a", NOW + timedelta(hours=2)), _a("b", NOW - timedelta(days=1))], NOW) == \
        "1 due in the next 24 hours, 1 overdue"
    assert summary_text([_a("a", NOW + timedelta(days=3))], NOW) == "Nothing due today. 1 due this week"
    assert summary_text([_a("a", NOW + timedelta(days=3), STATUS_DONE)], NOW) == "All caught up"


def test_relative_due_text():
    assert relative_due(_a("a", NOW + timedelta(hours=3)), NOW) == "3 h left"
    assert relative_due(_a("a", NOW + timedelta(days=4)), NOW) == "4 days left"
    assert relative_due(_a("a", NOW - timedelta(days=1)), NOW) == "24 h overdue"
    assert relative_due(_a("a", None), NOW) == ""
    assert relative_due(_a("a", NOW, STATUS_DONE), NOW) == "Done"


def test_student_step_is_all_or_nothing_in_the_todo_list():
    base = IMATH.login
    partial = LoginConfig(login_url="/x", username_selector="a", password_selector="b", submit_selector="c",
                          logged_in_selector="d", student=StudentStepConfig(username_selector="e"))
    cfg = type(IMATH)(**{**IMATH.__dict__, "base_url": "http://x", "login": partial})
    missing = missing_for_login(cfg)
    assert "login.student.password_selector" in missing and "login.student.submit_selector" in missing
    assert not any(m.startswith("login.student") for m in missing_for_login(
        type(IMATH)(**{**IMATH.__dict__, "base_url": "http://x", "login": LoginConfig(
            login_url="/x", username_selector="a", password_selector="b", submit_selector="c", logged_in_selector="d")})))
    assert base.student.username_selector == ""        # shipped config: no second step claimed
