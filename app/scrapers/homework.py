"""Reads the homework list of ManageBac or iMath. READ-ONLY: it only navigates and reads; the session blocks every
non-GET request. Both sites share this flow; what differs lives in site_config.py (URLs, selectors, login steps)."""

from __future__ import annotations

import logging
from typing import Callable, Optional

from playwright.sync_api import Error as PlaywrightError

from app.constants import PLATFORM_LABELS, STATUS_DONE
from app.errors import NotConfigured, SiteError
from app.models import Assignment
from app.scrapers.base import SiteSession
from app.scrapers.common import extract_assignments
from app.scrapers.parsing import clean
from app.site_config import missing_for_assignments

log = logging.getLogger(__name__)

MAX_DETAIL_PAGES = 80


def fetch_assignments(session: SiteSession, progress: Optional[Callable[[str], None]] = None) -> list[Assignment]:
    say = progress or (lambda _m: None)
    cfg = session.cfg
    label = PLATFORM_LABELS.get(session.platform, session.platform)
    missing = missing_for_assignments(cfg)
    if missing:
        raise NotConfigured(session.platform, "the homework list is not configured yet — fill in "
                                              "site_config.py: " + ", ".join(missing))
    say(f"{label}: logging in…")
    session.ensure_logged_in()
    say(f"{label}: checking for homework…")
    items = extract_assignments(session, cfg.assignments, session.platform)
    d = cfg.detail
    if d.fetch_details and (d.description_selector or d.attachment_selector):
        todo = [a for a in items if a.url and a.status != STATUS_DONE][:MAX_DETAIL_PAGES]
        for n, a in enumerate(todo, 1):
            say(f"{label}: reading details ({n}/{len(todo)})…")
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
        log.info("Could not read details for one assignment: %s", type(exc).__name__)
