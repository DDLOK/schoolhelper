"""The website: package freshness (offline) and an end-to-end run in real Chromium.

The browser test serves web/ locally WITH the Content-Security-Policy from web/_headers, so a policy that would
break Pyodide in production fails here. It needs internet once, to fetch Pyodide/SymPy from the jsdelivr CDN,
and is skipped when that is unreachable or Chromium is not installed.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def test_web_package_is_up_to_date():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_web.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_web_package_contains_engine_but_not_multiprocessing_service():
    files = json.loads((WEB / "mathpkg.json").read_text(encoding="utf-8"))["files"]
    assert "app/math_engine/solver.py" in files and "web_bridge.py" in files
    assert "app/math_engine/service.py" not in files
    assert not any("multiprocessing" in src for src in files.values())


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
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".mjs": "text/javascript",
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


@pytest.mark.browser
def test_website_end_to_end(site, tmp_path):
    from playwright.sync_api import Error, sync_playwright
    try:
        pw_ctx = sync_playwright().start()
        browser = pw_ctx.chromium.launch(headless=True)
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"Chromium unavailable: {exc}")
    try:
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(site)
        try:
            page.wait_for_selector("#engine-status:text-matches('^Maths engine ready')", timeout=180_000)
        except Error:
            status = page.inner_text("#engine-status")
            if "Could not start" in status or not status.startswith("Maths"):
                pytest.skip(f"Pyodide could not load (offline?): {status} / {errors[:2]}")
            raise
        assert not [e for e in errors if "Content Security Policy" in e], errors

        page.fill("#solve-input", "Solve x^2 - 5x + 6 = 0")
        page.click("#solve-btn")
        page.wait_for_selector("#solve-out .answer", timeout=60_000)
        answer = page.inner_text("#solve-out .answer")
        assert "x = 2" in answer and "x = 3" in answer
        assert page.locator("#solve-out .step").count() >= 3

        page.fill("#solve-input", "this is not a problem")
        page.click("#solve-btn")
        page.wait_for_selector("#solve-out .verdict-warn", timeout=60_000)

        page.click("[data-tab=check]")
        page.fill("#check-problem", "Solve x^2 - 5x + 6 = 0")
        page.fill("#check-answer", "x = 2")
        page.click("#check-btn")
        page.wait_for_selector("#check-out .card", timeout=60_000)
        assert "verdict-warn" in page.get_attribute("#check-out .card", "class")      # partial answer
        page.fill("#check-answer", "2, 3")
        page.click("#check-btn")
        page.wait_for_selector("#check-out .verdict-ok", timeout=60_000)

        page.click("[data-tab=practice]")
        page.fill("#practice-input", "Solve 2x + 3 = 7")
        page.click("#practice-btn")
        page.wait_for_selector("#practice-out details", timeout=60_000)
        assert page.locator("#practice-out .card").count() == 3

        page.click("[data-tab=dashboard]")
        export = tmp_path / "export.json"
        export.write_text(json.dumps({"app": "UNBEATABLE", "version": 1, "assignments": [
            {"platform": "managebac", "title": "<img src=x onerror=window.__xss=1>Essay", "subject": "English",
             "due_at": "2000-01-01T00:00:00+00:00", "status": "not_started", "url": "javascript:alert(1)"},
            {"platform": "imath", "title": "Quiz", "subject": "Math", "due_at": None, "status": "done"},
            "garbage", {"title": ""}]}), encoding="utf-8")
        page.set_input_files("#import-file", str(export))
        page.wait_for_selector("#dash-table tbody tr")
        assert page.locator("#dash-table tbody tr").count() == 2
        assert page.locator("tr.u-overdue").count() == 1 and page.locator("tr.u-done").count() == 1
        assert page.evaluate("window.__xss") is None                                  # imported text is inert
        assert page.locator("#dash-table a[href^='javascript']").count() == 0
        page.fill("#f-search", "quiz")
        assert page.locator("#dash-table tbody tr").count() == 1
        page.reload()
        page.click("[data-tab=dashboard]")
        page.wait_for_selector("#dash-table tbody tr")                                # persisted in localStorage
        assert page.locator("#dash-table tbody tr").count() == 2
    finally:
        browser.close()
        pw_ctx.stop()
