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
        assert page.inner_text("#headline") == "No homework yet"
        assert page.locator("#nav a").count() == 4 and page.locator("#rail-accounts .acct").count() == 2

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

        page.click("#nav a[data-route=accounts]")
        page.wait_for_selector("#accounts .card")
        cards = page.locator("#accounts .card")
        assert cards.count() == 2
        mb = cards.nth(0)
        assert "ManageBac" in mb.inner_text() and mb.locator(".stats b").nth(3).inner_text() == "2"   # 2 ManageBac items
        assert "imported just now" in page.locator("#rail-accounts").inner_text()
        page.click("#nav a[data-route=logins]")
        field = page.locator("#logins input").first
        field.fill("javascript:alert(1)")
        page.locator("#logins button:has-text('Save address')").first.click()
        assert "https://" in page.locator("#logins .small").first.inner_text()
        assert page.locator("#logins a[href^='javascript']").count() == 0
        field.fill("https://school.example/login")
        page.locator("#logins button:has-text('Save address')").first.click()
        link = page.locator("#logins a:has-text('Open ManageBac login')")
        assert link.get_attribute("href") == "https://school.example/login" and link.get_attribute("rel") == "noopener noreferrer"
        page.click("#nav a[data-route=more]")
        with page.expect_download() as dl:
            page.click("#export-btn")
        saved = json.loads(Path(dl.value.path()).read_text(encoding="utf-8"))
        assert len(saved["assignments"]) == 4

        page.reload()                                                              # kept in localStorage
        assert page.locator("#page-more").is_visible()                              # the route survives a reload
        page.click("#nav a[data-route=homework]")
        assert page.locator(".row").count() == 2
        page.click("#nav a[data-route=logins]")
        assert page.locator("#logins input").first.input_value() == "https://school.example/login"
        page.click("#nav a[data-route=accounts]")
        page.locator("#accounts button:has-text('Remove ManageBac')").click()   # confirm() dialog
        page.click("#nav a[data-route=homework]")
        assert page.locator(".row").count() == 1
        assert not outside, f"the page contacted other hosts: {outside}"
        assert not problems, problems
    finally:
        browser.close()
        pw_ctx.stop()
