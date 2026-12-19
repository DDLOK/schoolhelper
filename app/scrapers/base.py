"""Playwright browser session shared by the ManageBac and iMath modules.

Safety properties enforced here (not in the site modules, so they cannot be forgotten):

* READ-ONLY: once logged in, every request that is not GET/HEAD/OPTIONS is aborted at the
  network layer (unless the URL matches `read_only_allowed_post_url_patterns` in site_config).
  The app therefore cannot submit or change anything on either site, whatever the page does.
* Credentials are typed ONLY into a page whose host is the site's own host (or a host listed
  in `extra_login_hosts`). A redirect to any other host (e.g. a school SSO) stops with a
  "use manual login" message instead of typing the password there.
* 2FA / captcha: never bypassed. The caller is told (ChallengeRequired) and the GUI opens a
  VISIBLE window (`manual_login`) where the user finishes by hand; cookies are then reused.
* Saved cookies (Playwright storage_state) are encrypted at rest by SessionStore.
* Nothing here logs page content or secrets.

Everything is synchronous and must run in ONE worker thread (the GUI uses QThread workers).
"""

from __future__ import annotations

import logging
import re
import time
from typing import Callable, Optional
from urllib.parse import urljoin

from playwright.sync_api import Browser, BrowserContext, Page, Playwright
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

from app.credentials import SiteCredentials
from app.errors import (
    ChallengeRequired,
    LoginFailed,
    ManualLoginAborted,
    NotConfigured,
    SiteNetworkError,
)
from app.scrapers.parsing import host_of
from app.session_store import SessionStore
from app.site_config import SiteConfig, missing_for_login

log = logging.getLogger(__name__)

NAV_TIMEOUT_MS = 30_000
LOGIN_RESULT_TIMEOUT_S = 25
MANUAL_LOGIN_TIMEOUT_S = 300
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

MODE_LOGIN = "login"          # automatic login: non-GET only to the site's own hosts
MODE_MANUAL = "manual"        # the user is driving a visible window: nothing is blocked
MODE_READONLY = "readonly"    # reading data: only safe methods


def _page_key(url: str) -> str:
    return url.split("#")[0].split("?")[0]


class SiteSession:
    """Context manager owning one Chromium instance for one platform."""

    def __init__(
        self,
        cfg: SiteConfig,
        credentials: Optional[SiteCredentials],
        sessions: SessionStore,
        *,
        headless: bool = True,
        should_cancel: Optional[Callable[[], bool]] = None,
    ):
        self.cfg = cfg
        self.platform = cfg.platform
        self.credentials = credentials
        self.sessions = sessions
        self.headless = headless
        self.should_cancel = should_cancel or (lambda: False)
        self.mode = MODE_LOGIN
        self._pw: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        subdomain = credentials.subdomain if credentials else ""
        self.base_url = cfg.resolve_base_url(subdomain)
        self._allowed_hosts = self._compute_allowed_hosts()
        self._post_patterns = [re.compile(p) for p in cfg.read_only_allowed_post_url_patterns]
        self._login_pages: set[str] = set()

    # ------------------------------------------------------------------ lifecycle
    def __enter__(self) -> "SiteSession":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def open(self) -> None:
        if not self.base_url:
            raise NotConfigured(self.platform, "no site address is configured (site_config.py base_url "
                                               "and, for ManageBac, the subdomain in Settings)")
        try:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=self.headless)
            state = self.sessions.load(self.platform)
            self._context = self._browser.new_context(
                storage_state=state, accept_downloads=False, locale="en-US",
            )
            self._context.set_default_timeout(NAV_TIMEOUT_MS)
            self._context.set_default_navigation_timeout(NAV_TIMEOUT_MS)
            self._context.route("**/*", self._route)
            self.page = self._context.new_page()
        except PlaywrightError as exc:
            self.close()
            raise self._translate(exc) from None
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        for closer in (
            lambda: self._context and self._context.close(),
            lambda: self._browser and self._browser.close(),
            lambda: self._pw and self._pw.stop(),
        ):
            try:
                closer()
            except Exception:  # shutting down; nothing useful to do with the error
                pass
        self._context = self._browser = self._pw = None
        self.page = None

    # --------------------------------------------------------------- network guard
    def _compute_allowed_hosts(self) -> set[str]:
        hosts = {host_of(self.base_url)} if self.base_url else set()
        hosts.update(h.lower() for h in self.cfg.login.extra_login_hosts)
        login_url = self._abs(self.cfg.login.login_url) if self.cfg.login.login_url else ""
        if login_url:
            hosts.add(host_of(login_url))
        hosts.discard("")
        return hosts

    def _route(self, route) -> None:  # called by Playwright for every request
        request = route.request
        method = request.method.upper()
        if method in _SAFE_METHODS or self.mode == MODE_MANUAL:
            route.continue_()
            return
        if self.mode == MODE_LOGIN and host_of(request.url) in self._allowed_hosts and self._from_login_page(request):
            route.continue_()
            return
        if self.mode == MODE_READONLY and any(p.search(request.url) for p in self._post_patterns):
            route.continue_()
            return
        log.info("Blocked %s request (read-only mode) to host %s", method, host_of(request.url))
        route.abort()

    def _from_login_page(self, request) -> bool:
        """During automatic login only a login form itself may send a non-GET request.

        `_login_pages` holds the pages on which this session filled in and submitted a login form (the login page,
        and for a two-step login the student page). A page that loads right after the login (the dashboard)
        therefore cannot POST anything, even before the session has been switched to read-only mode.
        """
        try:
            frame_url = request.frame.url
        except Exception:
            return False
        if _page_key(frame_url) in self._login_pages:
            return True
        return host_of(frame_url) in {h.lower() for h in self.cfg.login.extra_login_hosts}

    # ---------------------------------------------------------------- navigation
    def _abs(self, url_or_path: str) -> str:
        return urljoin(self.base_url + "/", url_or_path)

    def current_host_allowed(self) -> bool:
        return self.page is not None and host_of(self.page.url) in self._allowed_hosts

    def goto(self, url_or_path: str) -> None:
        """Open a page of the site. Refuses to leave the site's own hosts."""
        assert self.page is not None
        url = self._abs(url_or_path)
        if host_of(url) not in self._allowed_hosts:
            raise SiteNetworkError(self.platform, f"refusing to open a page outside the site ({host_of(url)})")
        try:
            self.page.goto(url, wait_until="domcontentloaded")
            self._settle()
        except PlaywrightError as exc:
            raise self._translate(exc) from None

    def _settle(self) -> None:
        """Give client-side pages a moment to render after DOMContentLoaded."""
        assert self.page is not None
        try:
            self.page.wait_for_load_state("networkidle", timeout=8_000)
        except PlaywrightTimeout:
            pass  # chatty pages never go idle; selectors are awaited separately

    # --------------------------------------------------------------- state probes
    def _visible(self, selector: str) -> bool:
        if not selector or self.page is None:
            return False
        try:
            return self.page.locator(selector).first.is_visible()
        except PlaywrightError:
            return False

    def _wait_any(self, selectors: dict[str, str], timeout_s: float) -> Optional[str]:
        """Poll until one of the named selectors is visible; returns its name or None on timeout."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self.should_cancel():
                raise ManualLoginAborted(self.platform, "cancelled")
            if self.page is None or self.page.is_closed():
                return None
            for name, sel in selectors.items():
                if sel and self._visible(sel):
                    return name
            self.page.wait_for_timeout(250)
        return None

    def is_logged_in(self) -> bool:
        return self._visible(self.cfg.login.logged_in_selector)

    # --------------------------------------------------------------------- login
    def ensure_logged_in(self) -> None:
        """Make sure the browser holds a logged-in session (saved cookies first, then the form)."""
        missing = missing_for_login(self.cfg)
        if missing:
            raise NotConfigured(self.platform, "login is not configured yet — fill in site_config.py: "
                                + ", ".join(missing))
        assert self.page is not None
        login = self.cfg.login
        self.mode = MODE_LOGIN
        self.goto(login.login_url)

        if self._wait_any({"in": login.logged_in_selector}, 4):
            self._enter_readonly()
            return

        if self._challenge_visible():
            raise ChallengeRequired(self.platform, "2-step verification or a captcha is required — "
                                                   "use “Log in in a browser window”")
        if self.credentials is None or not self.credentials.username or not self.credentials.password:
            raise NotConfigured(self.platform, "no username/password saved — add them in Settings")
        if not self.current_host_allowed():
            raise ChallengeRequired(
                self.platform,
                f"the login page redirected to {host_of(self.page.url) or 'another site'}, which is not a "
                "configured login host — use “Log in in a browser window”, or add the host to "
                "extra_login_hosts in site_config.py",
            )
        self._submit_form(login.username_selector, login.password_selector, login.submit_selector,
                          self.credentials.username, self.credentials.password)

        student = login.student
        has_student = bool(student.username_selector.strip())
        outcomes = {"in": login.logged_in_selector, "error": login.login_error_selector,
                    "twofa": login.two_factor_selector, "captcha": login.captcha_selector}
        if has_student:
            outcomes["student"] = student.open_selector or student.username_selector
        result = self._wait_any(outcomes, LOGIN_RESULT_TIMEOUT_S)

        if result == "student":
            result = self._student_login(student, outcomes)

        if result == "in":
            self._enter_readonly()
            return
        if result in ("twofa", "captcha"):
            raise ChallengeRequired(self.platform, "2-step verification or a captcha is required — "
                                                   "use “Log in in a browser window”")
        if result == "error":
            raise LoginFailed(self.platform, "login failed — check password")
        if self._challenge_visible():
            raise ChallengeRequired(self.platform, "an extra verification step is required — "
                                                   "use “Log in in a browser window”")
        raise LoginFailed(self.platform, "login failed — check password (or the logged-in marker in "
                                         "site_config.py never appeared)")

    def _student_login(self, student, outcomes: dict[str, str]) -> Optional[str]:
        """Second step of a two-step login (e.g. a school portal first, then the student account)."""
        creds = self.credentials
        if creds is None or not creds.student_username or not creds.student_password:
            raise NotConfigured(self.platform, "no student login saved — add the student username and "
                                               "password in Settings")
        if not self.current_host_allowed():
            raise ChallengeRequired(self.platform, "the student login page is on a host that is not a configured "
                                                   "login host — use “Log in in a browser window”")
        assert self.page is not None
        try:
            if student.open_selector:
                self.page.click(student.open_selector)
                if not self._wait_any({"form": student.username_selector}, LOGIN_RESULT_TIMEOUT_S):
                    raise NotConfigured(self.platform, "student login form not found — update "
                                                       "login.student.username_selector in site_config.py")
        except PlaywrightTimeout:
            raise NotConfigured(self.platform, "student login button not found — update "
                                               "login.student.open_selector in site_config.py") from None
        except PlaywrightError as exc:
            raise self._translate(exc) from None
        self._submit_form(student.username_selector, student.password_selector, student.submit_selector,
                          creds.student_username, creds.student_password)
        outcomes = {k: v for k, v in outcomes.items() if k != "student"}
        return self._wait_any(outcomes, LOGIN_RESULT_TIMEOUT_S)

    def _submit_form(self, user_sel: str, pass_sel: str, submit_sel: str, user: str, password: str) -> None:
        assert self.page is not None
        self._login_pages.add(_page_key(self.page.url))       # the POST may only come from this page
        try:
            self.page.fill(user_sel, user)
            self.page.fill(pass_sel, password)
            self.page.click(submit_sel)
        except PlaywrightTimeout:
            raise NotConfigured(self.platform, "login form selector not found — update site_config.py "
                                               "(username/password/submit selector)") from None
        except PlaywrightError as exc:
            raise self._translate(exc) from None

    def _challenge_visible(self) -> bool:
        return self._visible(self.cfg.login.two_factor_selector) or self._visible(self.cfg.login.captcha_selector)

    def manual_login(self) -> None:
        """Visible window: the user logs in by hand (2FA/captcha/SSO). Cookies are saved afterwards."""
        login = self.cfg.login
        needed = [n for n, v in (("base_url", self.base_url), ("login.login_url", login.login_url),
                                 ("login.logged_in_selector", login.logged_in_selector)) if not v.strip()]
        if needed:
            raise NotConfigured(self.platform, "cannot detect a finished login — fill in site_config.py: "
                                + ", ".join(needed))
        assert self.page is not None
        self.mode = MODE_MANUAL
        self.goto(login.login_url)
        done = self._wait_any({"in": login.logged_in_selector}, MANUAL_LOGIN_TIMEOUT_S)
        if done != "in":
            if self.page is None or self.page.is_closed():
                raise ManualLoginAborted(self.platform, "the login window was closed before finishing")
            raise ManualLoginAborted(self.platform, "timed out waiting for the login to finish")
        self._enter_readonly()

    def _enter_readonly(self) -> None:
        self.mode = MODE_READONLY
        self.save_session()

    def save_session(self) -> None:
        if self._context is None:
            return
        try:
            self.sessions.save(self.platform, self._context.storage_state())
        except Exception:
            log.warning("Could not save the %s session cookies", self.platform)

    # -------------------------------------------------------------------- errors
    def _translate(self, exc: Exception):
        text = str(exc)
        if "Executable doesn't exist" in text or "playwright install" in text:
            return SiteNetworkError(self.platform, "the Chromium browser is not installed — run "
                                                   "“playwright install chromium” once")
        if isinstance(exc, PlaywrightTimeout):
            return SiteNetworkError(self.platform, "the site did not respond in time")
        if "ERR_NAME_NOT_RESOLVED" in text or "ERR_INTERNET_DISCONNECTED" in text or "ERR_CONNECTION" in text:
            return SiteNetworkError(self.platform, "could not reach the site — check the address and your "
                                                   "internet connection")
        return SiteNetworkError(self.platform, "the browser reported an error while loading the site")
