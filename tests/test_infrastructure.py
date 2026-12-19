"""Offline tests for profile security, credential storage, encrypted sessions, SQLite cache, parsing, urgency."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app import security
from app.constants import (
    PLATFORM_IMATH, PLATFORM_MANAGEBAC, STATUS_DONE, STATUS_IN_PROGRESS, STATUS_NOT_STARTED, STATUS_UNKNOWN,
)
from app.credentials import CredentialStore, SiteCredentials
from app.models import Assignment, ImathProblem, Urgency, urgency
from app.scrapers.parsing import clean, id_from_href, normalize_status, parse_due, stable_id
from app.services.notifier import due_soon, format_notification
from app.session_store import SessionStore
from app.settings import Settings


# ------------------------------------------------------------------------------- security
def test_password_hash_roundtrip():
    h = security.hash_password("correct horse battery")
    assert h != "correct horse battery" and h.startswith("$argon2")
    assert security.verify_password(h, "correct horse battery")
    assert not security.verify_password(h, "wrong password!!")
    assert not security.verify_password("not a hash", "x")


def test_password_policy():
    assert security.password_problem("short")
    assert not security.password_problem("long enough password")


def test_remember_token():
    t = security.new_token()
    d = security.token_digest(t)
    assert security.tokens_match(t, d)
    assert not security.tokens_match(t + "x", d)
    assert t != security.new_token()


# ---------------------------------------------------------------------------- credentials
def test_credentials_roundtrip_and_delete(memory_keyring):
    store = CredentialStore()
    assert store.get(PLATFORM_MANAGEBAC) is None
    store.set(PLATFORM_MANAGEBAC, SiteCredentials("a@b.c", "pw-secret", "myschool"))
    got = store.get(PLATFORM_MANAGEBAC)
    assert got and got.username == "a@b.c" and got.password == "pw-secret" and got.subdomain == "myschool"
    assert "pw-secret" not in repr(got)
    store.delete_all()
    assert store.get(PLATFORM_MANAGEBAC) is None
    store.delete_all()  # deleting what does not exist must not raise


def test_session_key_is_stable(memory_keyring):
    store = CredentialStore()
    assert store.session_key() == store.session_key()


def test_remember_token_storage(memory_keyring):
    store = CredentialStore()
    assert store.get_remember_token() is None
    store.set_remember_token("tok")
    assert store.get_remember_token() == "tok"
    store.delete_remember_token()
    assert store.get_remember_token() is None


# ------------------------------------------------------------------------ session store
def test_session_encrypted_at_rest(memory_keyring, tmp_path):
    sessions = SessionStore(CredentialStore(), tmp_path)
    state = {"cookies": [{"name": "sid", "value": "SUPERSECRETCOOKIE", "domain": "x.test"}], "origins": []}
    sessions.save("managebac", state)
    raw = (tmp_path / "managebac.session").read_bytes()
    assert b"SUPERSECRETCOOKIE" not in raw and b"sid" not in raw
    assert sessions.load("managebac") == state
    sessions.delete("managebac")
    assert sessions.load("managebac") is None


def test_session_with_wrong_key_is_ignored(memory_keyring, tmp_path):
    sessions = SessionStore(CredentialStore(), tmp_path)
    sessions.save("imath", {"cookies": [], "origins": []})
    memory_keyring.store.clear()          # key lost -> cannot decrypt, must not crash
    assert sessions.load("imath") is None


# ------------------------------------------------------------------------------ database
def test_profile_and_settings(db):
    assert not db.has_profile()
    db.create_profile("sam", "hash")
    assert db.has_profile() and db.get_profile()["username"] == "sam"
    s = Settings(db)
    assert s.theme == "dark" and s.sync_interval_minutes == 30 and not s.auto_sync
    s.theme = "light"
    s.sync_interval_minutes = 1          # clamped to the minimum
    s.auto_sync = True
    s2 = Settings(db).snapshot()
    assert s2.theme == "light" and s2.sync_interval_minutes == 5 and s2.auto_sync


def _a(ext, title, due, status=STATUS_NOT_STARTED, platform=PLATFORM_MANAGEBAC, subject="Math"):
    return Assignment(platform=platform, external_id=ext, title=title, subject=subject, due_at=due, status=status)


def test_assignments_replace_per_platform_and_keep_notified_marker(db):
    due = datetime.now(timezone.utc) + timedelta(hours=5)
    db.replace_assignments(PLATFORM_MANAGEBAC, [_a("1", "HW1", due), _a("2", "HW2", None)])
    db.replace_assignments(PLATFORM_IMATH, [_a("9", "Quiz", due, platform=PLATFORM_IMATH)])
    assert len(db.list_assignments()) == 3
    db.mark_notified("managebac:1", due)
    db.replace_assignments(PLATFORM_MANAGEBAC, [_a("1", "HW1 renamed", due)])
    rows = {a.id: a for a in db.list_assignments()}
    assert set(rows) == {"managebac:1", "imath:9"}
    assert rows["managebac:1"].notified_due is not None          # same due date -> still announced
    db.replace_assignments(PLATFORM_MANAGEBAC, [_a("1", "HW1", due + timedelta(days=1))])
    assert db.get_assignment("managebac:1").notified_due is None  # due date moved -> announce again


def test_problems_orphans_solutions_sync_state_and_clear(db):
    db.replace_assignments(PLATFORM_IMATH, [_a("9", "Quiz", None, platform=PLATFORM_IMATH)])
    db.replace_problems("imath:9", [ImathProblem("imath:9", 1, "Solve x+1=2", "p1", ["a.png"])])
    db.replace_problems("imath:gone", [ImathProblem("imath:gone", 1, "old", "p9")])
    db.delete_orphan_problems()
    probs = db.list_problems()
    assert [p.text for p in probs] == ["Solve x+1=2"] and probs[0].images == ["a.png"]
    db.put_solution("k", '{"a":1}')
    assert db.get_solution("k") == '{"a":1}'
    db.set_sync_state("imath", True, "ok")
    db.set_sync_state("imath", False, "boom")
    st = db.get_sync_state("imath")
    assert st["ok"] == 0 and st["message"] == "boom" and st["last_success_at"]   # success time is kept
    db.create_profile("sam", "h")
    db.clear_cache()
    assert db.list_assignments() == [] and db.list_problems() == [] and db.get_solution("k") is None
    assert db.has_profile()


# -------------------------------------------------------------------------------- parsing
def test_clean_and_ids():
    assert clean("  a\xa0 b\n c ") == "a b c"
    assert stable_id("HW 1", "Math", "5 May") == stable_id(" hw 1 ", "math", "5 may")
    assert id_from_href("/tasks/1234/view", r"/tasks/(\d+)") == "1234"
    assert id_from_href("/x", r"/tasks/(\d+)") == "" and id_from_href("/x", "(") == ""


def test_parse_due_formats_iso_and_date_only():
    d = parse_due("05 May 2030, 14:30", ["%d %b %Y, %H:%M"], "UTC")
    assert d == datetime(2030, 5, 5, 14, 30, tzinfo=timezone.utc)
    d = parse_due("5 May 2030", ["%d %B %Y", "%d %b %Y"], "UTC")           # date only -> end of day
    assert d == datetime(2030, 5, 5, 23, 59, tzinfo=timezone.utc)
    assert parse_due("2030-05-05T10:00:00Z") == datetime(2030, 5, 5, 10, 0, tzinfo=timezone.utc)
    assert parse_due("2030-05-05", tz_name="UTC") == datetime(2030, 5, 5, 23, 59, tzinfo=timezone.utc)
    assert parse_due("someday soon") is None and parse_due("") is None and parse_due(None) is None


def test_parse_due_timezone_conversion():
    d = parse_due("2030-01-10 09:00", ["%Y-%m-%d %H:%M"], "America/New_York")
    assert d == datetime(2030, 1, 10, 14, 0, tzinfo=timezone.utc)


def test_normalize_status():
    m = {"Submitted": STATUS_DONE, "in progress": STATUS_IN_PROGRESS}
    assert normalize_status(" SUBMITTED ", m) == STATUS_DONE
    assert normalize_status("In  Progress", {**m, "in progress": STATUS_IN_PROGRESS}) in (STATUS_IN_PROGRESS, STATUS_UNKNOWN)
    assert normalize_status("who knows", m) == STATUS_UNKNOWN and normalize_status("", m) == STATUS_UNKNOWN


# -------------------------------------------------------------------------------- urgency
NOW = datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("delta,status,expected", [
    (timedelta(hours=-1), STATUS_NOT_STARTED, Urgency.OVERDUE),
    (timedelta(hours=-1), STATUS_DONE, Urgency.DONE),
    (timedelta(hours=23), STATUS_IN_PROGRESS, Urgency.DUE_24H),
    (timedelta(hours=24), STATUS_NOT_STARTED, Urgency.DUE_24H),
    (timedelta(hours=25), STATUS_NOT_STARTED, Urgency.DUE_WEEK),
    (timedelta(days=7), STATUS_NOT_STARTED, Urgency.DUE_WEEK),
    (timedelta(days=8), STATUS_NOT_STARTED, Urgency.LATER),
    (None, STATUS_NOT_STARTED, Urgency.NO_DATE),
])
def test_urgency(delta, status, expected):
    due = None if delta is None else NOW + delta
    assert urgency(due, status, NOW) is expected


def test_due_soon_notifier():
    items = [_a("1", "soon", NOW + timedelta(hours=3)), _a("2", "later", NOW + timedelta(days=3)),
             _a("3", "done", NOW + timedelta(hours=2), STATUS_DONE), _a("4", "late", NOW - timedelta(hours=1))]
    items[0].notified_due = None
    assert [a.title for a in due_soon(items, NOW)] == ["soon"]
    items[0].notified_due = items[0].due_at.astimezone(timezone.utc).isoformat()
    assert due_soon(items, NOW) == []
    title, body = format_notification([_a("1", "A", NOW + timedelta(hours=1)), _a("2", "B", NOW + timedelta(hours=2))])
    assert "2 assignments" in title and "A" in body and "B" in body


def test_web_export_has_no_secrets_and_is_valid_json():
    import json
    from app.services.export import assignments_to_web_json
    a = Assignment(PLATFORM_MANAGEBAC, "1", "HW", "Math", NOW, STATUS_NOT_STARTED, description="private notes",
                   url="https://x.test/1")
    data = json.loads(assignments_to_web_json([a]))
    assert data["app"] and data["version"] == 1
    row = data["assignments"][0]
    assert row["title"] == "HW" and row["due_at"].startswith("2030-01-01") and "description" not in row
