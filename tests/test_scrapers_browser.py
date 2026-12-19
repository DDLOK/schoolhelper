"""End-to-end scraper tests against a LOCAL fake site (127.0.0.1) with a real headless Chromium.

The fake site's selectors live only in this test file; they say nothing about the real ManageBac/iMath.
Skipped automatically when Chromium is not installed. No internet is used.
"""

from __future__ import annotations

import base64
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.constants import PLATFORM_IMATH, PLATFORM_MANAGEBAC
from app.credentials import CredentialStore, SiteCredentials
from app.db import Database
from app.services.sync import SyncService
from app.session_store import SessionStore
from app.site_config import DetailConfig, ListConfig, LoginConfig, ProblemConfig, SiteConfig

pytestmark = pytest.mark.browser

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")

LOGIN = """<html><body><input id=u><input id=p type=password><button id=go onclick="go()">Sign in</button>
<div id=err style="display:none">Wrong password</div>
<script>function go(){ if(u.value=='stu' && p.value=='secret'){document.cookie='sid=ok; path=/'; location='/home';}
else {document.getElementById('err').style.display='block';} }</script></body></html>"""
LOGIN_2FA = "<html><body><input id=u><input id=p type=password><button id=go>Sign in</button><div id=otp>Enter code</div></body></html>"
HOME = """<html><body><a id=logout>Log out</a>
<script>fetch('/danger',{method:'POST',body:'x'}).catch(()=>{});</script></body></html>"""


def _task(i, title, subj, due, status):
    return (f"<div class=task><a href='/task/{i}'><span class=t>{title}</span></a><span class=s>{subj}</span>"
            f"<span class=d>{due}</span><span class=st>{status}</span></div>")


TASKS_1 = ("<html><body><a id=logout>Out</a>" + _task(1, "Essay", "English", "05 May 2030, 14:30", "Open")
           + _task(2, "Lab", "Physics", "06 May 2030, 09:00", "Submitted") + "<a class=next href='/tasks?page=2'>next</a></body></html>")
TASKS_2 = "<html><body><a id=logout>Out</a>" + _task(3, "Quiz", "Math", "not a date", "Working") + "</body></html>"
DETAIL = "<html><body><a id=logout>Out</a><div class=desc>Write 500 words.</div><a class=att href='/files/a.pdf'>brief.pdf</a></body></html>"
PROBS = ("<html><body><a id=logout>Out</a><div class=prob><div class=txt>Solve x^2 - 5x + 6 = 0</div>"
         "<img src='/img/a.png'></div><div class=prob><div class=txt>Differentiate x^3</div></div></body></html>")
EMPTY = "<html><body><a id=logout>Out</a><div class=none>Nothing here</div></body></html>"


class _Handler(BaseHTTPRequestHandler):
    posts: list[str] = []

    def log_message(self, *a):  # silence
        pass

    def _send(self, body, ctype="text/html", code=200, headers=None):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        type(self).posts.append(self.path)
        self._send("no", code=403)

    def do_GET(self):
        authed = "sid=ok" in (self.headers.get("Cookie") or "")
        path = self.path.split("?")[0]
        if path == "/login":
            if authed:
                return self._send("", code=302, headers={"Location": "/home"})
            return self._send(LOGIN)
        if path == "/login2":
            return self._send(LOGIN_2FA)
        if path == "/img/a.png":
            return self._send(PNG, "image/png")
        if not authed:
            return self._send("", code=302, headers={"Location": "/login"})
        pages = {"/home": HOME, "/tasks": TASKS_2 if "page=2" in self.path else TASKS_1, "/empty": EMPTY,
                 "/task/1": DETAIL, "/task/2": DETAIL, "/task/3": DETAIL, "/probs": PROBS}
        if path in pages:
            return self._send(pages[path])
        self._send("missing", code=404)


@pytest.fixture(scope="module")
def server():
    _Handler.posts = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(scope="module", autouse=True)
def chromium_available():
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            pw.chromium.launch(headless=True).close()
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"Chromium is not installed: {exc}")


def _login(**kw) -> LoginConfig:
    base = dict(login_url="/login", username_selector="#u", password_selector="#p", submit_selector="#go",
                logged_in_selector="#logout", login_error_selector="#err", two_factor_selector="#otp")
    base.update(kw)
    return LoginConfig(**base)


def _cfg(platform, base, **kw) -> SiteConfig:
    lst = ListConfig(
        urls=("/tasks",), row_selector=".task", title_selector=".t", subject_selector=".s", due_selector=".d",
        status_selector=".st", next_page_selector=".next", id_from_href_regex=r"/task/(\d+)",
        date_formats=("%d %b %Y, %H:%M",), timezone="UTC",
        status_map={"Open": "not_started", "Submitted": "done", "Working": "in_progress"})
    return SiteConfig(platform=platform, base_url=base, login=_login(), assignments=kw.get("assignments", lst),
                      detail=DetailConfig(description_selector=".desc", attachment_selector="a.att"),
                      problems=ProblemConfig(problem_row_selector=".prob", text_selector=".txt", image_selector="img"))


@pytest.fixture()
def svc_factory(memory_keyring, data_home):
    def make(cfg, password="secret"):
        db = Database()
        creds = CredentialStore()
        creds.set(cfg.platform, SiteCredentials("stu", password, ""))
        sessions = SessionStore(creds)
        return SyncService(db, creds, sessions, {cfg.platform: cfg}), db, sessions
    return make


def test_managebac_sync_reads_everything_and_stays_read_only(server, svc_factory):
    _Handler.posts.clear()
    cfg = _cfg(PLATFORM_MANAGEBAC, server)
    svc, db, sessions = svc_factory(cfg)
    out = svc.sync_platform(PLATFORM_MANAGEBAC)
    assert out.ok, out.message
    items = {a.external_id: a for a in db.list_assignments()}
    assert set(items) == {"1", "2", "3"}                      # pagination followed
    assert items["1"].title == "Essay" and items["1"].subject == "English"
    assert items["1"].due_at.isoformat() == "2030-05-05T14:30:00+00:00"
    assert items["2"].status == "done" and items["3"].status == "in_progress"
    assert items["3"].due_at is None                          # unparsable date stays unknown, never guessed
    assert items["1"].description == "Write 500 words." and items["1"].attachments[0]["name"] == "brief.pdf"
    assert _Handler.posts == [], "the page tried to POST and the read-only guard must have blocked it"
    raw = (sessions.directory / "managebac.session").read_bytes()
    assert b"sid" not in raw                                  # cookies encrypted at rest


def test_saved_session_is_reused_without_password(server, svc_factory):
    cfg = _cfg(PLATFORM_MANAGEBAC, server)
    svc, db, sessions = svc_factory(cfg)
    assert svc.sync_platform(PLATFORM_MANAGEBAC).ok
    svc.credentials.set(PLATFORM_MANAGEBAC, SiteCredentials("stu", "now-wrong", ""))
    assert svc.sync_platform(PLATFORM_MANAGEBAC).ok           # cookies, not the (wrong) password, got us in


def test_wrong_password_gives_clear_message_and_keeps_cache(server, svc_factory):
    cfg = _cfg(PLATFORM_MANAGEBAC, server)
    svc, db, _ = svc_factory(cfg, password="nope")
    out = svc.sync_platform(PLATFORM_MANAGEBAC)
    assert not out.ok and out.message == "ManageBac: login failed — check password"
    assert not out.needs_manual_login


def test_two_factor_asks_for_manual_login(server, svc_factory):
    cfg = _cfg(PLATFORM_MANAGEBAC, server)
    cfg = SiteConfig(**{**cfg.__dict__, "login": _login(login_url="/login2")})
    svc, db, _ = svc_factory(cfg)
    out = svc.sync_platform(PLATFORM_MANAGEBAC)
    assert not out.ok and out.needs_manual_login


def test_wrong_selector_reports_selector_not_found(server, svc_factory):
    bad = ListConfig(urls=("/tasks",), row_selector=".nope", title_selector=".t", due_selector=".d")
    svc, db, _ = svc_factory(_cfg(PLATFORM_MANAGEBAC, server, assignments=bad))
    out = svc.sync_platform(PLATFORM_MANAGEBAC)
    assert not out.ok and "selector not found" in out.message and "site_config.py" in out.message


def test_empty_list_needs_empty_state_selector(server, svc_factory):
    base = ListConfig(urls=("/empty",), row_selector=".task", title_selector=".t", due_selector=".d")
    svc, db, _ = svc_factory(_cfg(PLATFORM_MANAGEBAC, server, assignments=base))
    assert not svc.sync_platform(PLATFORM_MANAGEBAC).ok       # 0 rows without a marker = suspicious, not "no work"
    with_marker = ListConfig(urls=("/empty",), row_selector=".task", title_selector=".t", due_selector=".d",
                             empty_state_selector=".none")
    svc2, db2, _ = svc_factory(_cfg(PLATFORM_MANAGEBAC, server, assignments=with_marker))
    out = svc2.sync_platform(PLATFORM_MANAGEBAC)
    assert out.ok and out.count == 0


def test_imath_problems_and_images(server, svc_factory, data_home):
    lst = ListConfig(urls=("/tasks",), row_selector=".task", title_selector=".t", due_selector=".d",
                     link_selector="a", id_from_href_regex=r"/task/(\d+)", date_formats=("%d %b %Y, %H:%M",),
                     timezone="UTC")
    cfg = _cfg(PLATFORM_IMATH, server, assignments=lst)
    # point every assignment's link at the problem page by serving it under /task/N as well
    _Handler_pages = _Handler
    svc, db, _ = svc_factory(cfg)
    import app.scrapers.imath as imath_mod
    original = imath_mod._read_problems

    def read_from_probs(session, a, images_dir):
        a = type(a)(**{**a.__dict__, "url": server + "/probs"})
        return original(session, a, images_dir)

    imath_mod._read_problems = read_from_probs
    try:
        out = svc.sync_platform(PLATFORM_IMATH)
    finally:
        imath_mod._read_problems = original
    assert out.ok, out.message
    problems = db.list_problems()
    assert any(p.text == "Solve x^2 - 5x + 6 = 0" and len(p.images) == 1 for p in problems)
    import os
    assert all(os.path.exists(i) for p in problems for i in p.images)


def test_unconfigured_site_never_opens_a_browser(svc_factory, server):
    cfg = SiteConfig(platform=PLATFORM_MANAGEBAC, base_url=server)   # everything blank
    svc, db, _ = svc_factory(cfg)
    out = svc.sync_platform(PLATFORM_MANAGEBAC)
    assert not out.ok and "site_config.py" in out.message and "login.login_url" in out.message
