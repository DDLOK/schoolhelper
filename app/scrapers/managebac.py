"""ManageBac reader. READ-ONLY: it only navigates and reads; the session blocks every non-GET request.

All URLs/selectors come from site_config.MANAGEBAC (UNVERIFIED until you fill them in).
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

from playwright.sync_api import Error as PlaywrightError

from app.constants import PLATFORM_MANAGEBAC, STATUS_DONE
from app.errors import NotConfigured, SiteError
from app.models import Assignment
from app.scrapers.base import SiteSession
from app.scrapers.common import extract_assignments
from app.scrapers.parsing import clean
from app.site_config import SiteConfig, missing_for_assignments

log = logging.getLogger(__name__)

MAX_DETAIL_PAGES = 80


def fetch_assignments(session: SiteSession, progress: Optional[Callable[[str], None]] = None) -> list[Assignment]:
    say = progress or (lambda _m: None)
    cfg: SiteConfig = session.cfg
    missing = missing_for_assignments(cfg)
    if missing:
        raise NotConfigured(PLATFORM_MANAGEBAC, "the task list is not configured yet — fill in "
                                                "site_config.py: " + ", ".join(missing))
    say("ManageBac: logging in…")
    session.ensure_logged_in()
    say("ManageBac: reading tasks…")
    items = extract_assignments(session, cfg.assignments, PLATFORM_MANAGEBAC)
    d = cfg.detail
    if d.fetch_details and (d.description_selector or d.attachment_selector):
        todo = [a for a in items if a.url and a.status != STATUS_DONE][:MAX_DETAIL_PAGES]
        for n, a in enumerate(todo, 1):
            say(f"ManageBac: reading task details ({n}/{len(todo)})…")
            _read_detail(session, a)
    session.save_session()
    return items


def _read_detail(session: SiteSession, a: Assignment) -> None:
    """Best effort: a broken detail page never fails the whole sync."""
    d = session.cfg.detail
    page = session.page
    assert page is not None
    try:
        session.goto(a.url)
        if d.description_selector:
            loc = page.locator(d.description_selector).first
            if loc.count():
                a.description = clean(loc.inner_text(timeout=4_000))[:8000]
        if d.attachment_selector:
            files = []
            links = page.locator(d.attachment_selector)
            for i in range(min(links.count(), 30)):
                link = links.nth(i)
                href = link.get_attribute("href") or ""
                name = clean(link.inner_text(timeout=2_000)) or href.rsplit("/", 1)[-1]
                if href:
                    files.append({"name": name, "url": session._abs(href)})
            a.attachments = files
    except (SiteError, PlaywrightError) as exc:
        log.info("Could not read details for one task: %s", type(exc).__name__)
