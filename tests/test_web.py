"""The website, in real Chromium, served locally WITH the Content-Security-Policy from web/_headers.

No internet is needed: the page loads nothing from any other host (the CSP forbids it). The test feeds it a file made
by the desktop app's own exporter, so a change to either side of that format fails here.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.models import Assignment
from app.services.export import assignments_to_web_json

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def _headers() -> dict[str, str]:
    out, active = {}, False
    for line in (WEB / "_headers").read_text(encoding="utf-8").splitlines():
        if line.startswith("/*"):
            active = True
        elif line and not line.startswith(" "):
            active = False
        elif active and ":" in line:
            k, v = line.strip().split(":", 1)
            out[k.strip()] = v.strip()
    return out


class _Handler(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript",
                      ".json": "application/json", "": "application/octet-stream"}

    def end_headers(self):
        for k, v in _headers().items():
            self.send_header(k, v)
        super().end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Handler, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


def test_csp_allows_only_the_sites_own_files():
    csp = _headers()["Content-Security-Policy"]
    assert "default-src 'none'" in csp and "connect-src 'none'" in csp and "script-src 'self'" in csp
    assert "http" not in csp and "unsafe" not in csp          # no other host, no eval/inline
    assert not (WEB / "worker.js").exists() and not (WEB / "mathpkg.json").exists()


@pytest.mark.browser
def test_website_end_to_end(site, tmp_path):
    from playwright.sync_api import sync_playwright
    try:
        pw_ctx = sync_playwright().start()
        browser = pw_ctx.chromium.launch(headless=True)
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"Chromium unavailable: {exc}")
    try:
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()
        problems: list[str] = []
        page.on("pageerror", lambda e: problems.append(str(e)))
        page.on("console", lambda m: problems.append(m.text) if m.type in ("error", "warning") else None)
        outside: list[str] = []
        page.on("request", lambda r: outside.append(r.url) if not r.url.startswith(site) and not r.url.startswith("blob:") else None)
        page.on("dialog", lambda d: d.accept())
        page.goto(site)

        # --- sign up (a local lock) ------------------------------------------------------------------------
        assert page.locator("#gate").is_visible() and page.locator("#shell").is_hidden()
        assert page.inner_text("#gate-title") == "Create your profile"
        page.fill("#g-name", "Sam")
        page.fill("#g-pass", "short")
        page.fill("#g-pass2", "short")
        page.click("#g-submit")
        assert "8 characters" in page.inner_text("#g-error")
        page.fill("#g-pass", "correct horse")
        page.fill("#g-pass2", "different")
        page.click("#g-submit")
        assert "not the same" in page.inner_text("#g-error")
        page.fill("#g-pass2", "correct horse")
        page.click("#g-submit")
        page.wait_for_selector("#shell:not([hidden])")
        stored = page.evaluate("localStorage.getItem('unbeatable.profile.v1')")
        assert "correct horse" not in stored and '"hash"' in stored and '"salt"' in stored   # only a salted hash
        assert "Signed in as Sam" in page.inner_text("#who")
        assert page.inner_text("#headline") == "No homework yet"
        assert page.locator("#nav a").count() == 4 and page.locator("#rail-accounts .acct").count() == 2

        # --- log out / log in --------------------------------------------------------------------------------
        page.click("#logout")
        assert page.locator("#gate").is_visible() and page.inner_text("#gate-title") == "Log in"
        page.fill("#g-pass", "wrong password")
        page.click("#g-submit")
        page.wait_for_selector("#g-error:text('not right')")
        assert page.locator("#shell").is_hidden()
        page.wait_for_selector("#g-submit:not([disabled])")
        page.fill("#g-pass", "correct horse")
        page.click("#g-submit")
        page.wait_for_selector("#shell:not([hidden])")

        now = datetime.now(timezone.utc)
        exported = assignments_to_web_json([
            Assignment("managebac", "1", "<img src=x onerror=window.__xss=1>Essay", "English", now - timedelta(days=1),
                       url="javascript:alert(1)"),
            Assignment("managebac", "2", "Lab report", "Physics", now + timedelta(hours=5), url="https://example.org/lab"),
            Assignment("imath", "9", "Quadratics", "Math", now + timedelta(days=3)),
            Assignment("imath", "10", "Old quiz", "Math", None, "done"),
        ])
        f = tmp_path / "homework.json"
        f.write_text(exported, encoding="utf-8")
        page.set_input_files("#import-file", str(f))
        page.wait_for_selector(".row")
        assert page.inner_text("#headline") == "1 due in the next 24 hours, 1 overdue"
        assert page.locator(".row").count() == 3                                   # done is hidden by default
        assert page.locator(".group.overdue").count() == 1
        assert page.evaluate("window.__xss") is None                               # imported text is inert
        assert page.locator("a[href^='javascript']").count() == 0

        page.check("#f-done")
        assert page.locator(".row").count() == 4
        page.uncheck("#f-done")

        page.click("#seg button:has-text('iMath')")
        assert page.locator(".row").count() == 1
        page.click("#seg button:has-text('All')")
        page.fill("#f-search", "lab")
        assert page.locator(".row").count() == 1

        row = page.locator(".row").first
        row.locator(".head").click()
        assert row.locator(".detail").is_visible()
        assert row.locator("a").get_attribute("href") == "https://example.org/lab"
        row.get_by_text("Mark as done").click()
        page.fill("#f-search", "")
        assert page.inner_text("#headline") == "1 overdue"

        # --- accounts ----------------------------------------------------------------------------------------
        page.click("#nav a[data-route=accounts]")
        page.wait_for_selector("#accounts .card")
        assert "No accounts yet" in page.inner_text("#accounts")
        page.click("#add-account")
        page.select_option("#a-site", "managebac")
        page.fill("#a-name", "School ManageBac")
        page.fill("#a-user", "sam@school.example")
        page.fill("#a-url", "javascript:alert(1)")
        page.click("#acct-form button[type=submit]")
        assert "https://" in page.inner_text("#a-error") and page.locator("#acct-dialog").is_visible()
        page.fill("#a-url", "https://school.example/login")
        page.click("#acct-form button[type=submit]")
        page.wait_for_selector("#accounts .card:has-text('School ManageBac')")
        card = page.locator("#accounts .card").first
        assert "sam@school.example" in card.inner_text() and "school.example" in card.inner_text()
        assert card.locator(".stats b").nth(3).inner_text() == "2"                   # the 2 ManageBac items
        link = card.locator("a:has-text('Open login page')")
        assert link.get_attribute("href") == "https://school.example/login" and link.get_attribute("rel") == "noopener noreferrer"
        page.click("#add-account")                                                   # iMath has two logins
        page.select_option("#a-site", "imath")
        assert page.locator("#a-student").is_visible() and "Portal" in page.inner_text("#a-user-label")
        page.fill("#a-name", "iMath")
        page.fill("#a-user", "portal-user")
        page.fill("#a-url", "https://portal.example/login")
        page.fill("#a-suser", "kid-user")
        page.fill("#a-surl", "https://student.example/login")
        page.click("#acct-form button[type=submit]")
        page.wait_for_selector("#accounts .card:has-text('iMath')")
        im = page.locator("#accounts .card:has-text('Student: kid-user')")
        assert "Portal: portal-user" in im.inner_text()
        assert im.locator("a:has-text('Open portal login')").get_attribute("href") == "https://portal.example/login"
        assert im.locator("a:has-text('Open student login')").get_attribute("href") == "https://student.example/login"
        page.click("#add-account")
        page.select_option("#a-site", "managebac")
        assert page.locator("#a-student").is_hidden()                                # one login only
        page.click("#a-cancel")
        page.click("#add-account")                                                   # "and more": any other site
        page.select_option("#a-site", "other")
        page.fill("#a-name", "Library")
        page.fill("#a-url", "https://library.example/")
        page.click("#acct-form button[type=submit]")
        page.wait_for_selector("#accounts .card:has-text('Library')")
        assert page.locator("#accounts .card").count() == 3
        stored_accounts = page.evaluate("localStorage.getItem('unbeatable.accounts.v1')")
        assert "password" not in stored_accounts.lower()                             # never a password
        page.click("#nav a[data-route=logins]")
        page.wait_for_selector("#logins .card")
        assert page.locator("#logins .card:has-text('School ManageBac') a:has-text('Open login page')").count() == 1
        two = page.locator("#logins .card:has-text('Student: kid-user')")
        assert two.locator("a").count() == 2 and two.locator("a").nth(0).inner_text() == "Open portal login"   # portal first
        assert "imported just now" in page.locator("#rail-accounts").inner_text()

        page.click("#nav a[data-route=more]")
        with page.expect_download() as dl:
            page.click("#export-btn")
        saved = json.loads(Path(dl.value.path()).read_text(encoding="utf-8"))
        assert len(saved["assignments"]) == 4

        page.reload()                                                              # same tab stays logged in
        assert page.locator("#shell").is_visible() and page.locator("#page-more").is_visible()
        page.click("#nav a[data-route=homework]")
        assert page.locator(".row").count() == 2
        page.click("#nav a[data-route=accounts]")
        page.wait_for_selector("#accounts .card")
        page.locator("#accounts button:has-text('Remove account')").first.click()    # confirm() dialog accepted
        assert page.locator("#accounts .card").count() == 2
        page.locator("#accounts button:has-text('Remove account')").first.click()
        page.wait_for_function("document.querySelectorAll('#accounts .card').length === 1")
        page.locator("#accounts button:has-text('Remove account')").first.click()
        page.wait_for_selector("#accounts .card:has-text('No accounts yet')")

        # a new tab (no session) must ask for the password again
        other = context.new_page()
        other.on("dialog", lambda d: d.accept())
        other.goto(site)
        assert other.locator("#gate").is_visible() and other.inner_text("#gate-title") == "Log in"
        other.click("#g-reset")                                                    # forgot password: wipes the browser
        assert other.inner_text("#gate-title") == "Create your profile"
        assert other.evaluate("localStorage.getItem('unbeatable.assignments.v1')") is None

        assert not outside, f"the page contacted other hosts: {outside}"
        assert not problems, problems
    finally:
        browser.close()
        pw_ctx.stop()
