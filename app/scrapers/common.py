"""Config-driven extraction shared by both site modules. Nothing here knows any real selector."""

from __future__ import annotations

import logging
import time
from typing import Optional

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator

from app.constants import STATUS_NOT_STARTED, STATUS_UNKNOWN
from app.errors import SelectorNotFound, SiteNetworkError
from app.models import Assignment
from app.scrapers.base import SiteSession
from app.scrapers.parsing import clean, id_from_href, normalize_status, parse_due, stable_id
from app.site_config import ListConfig

log = logging.getLogger(__name__)

ROWS_TIMEOUT_MS = 12_000


def _text(row: Locator, selector: str) -> str:
    if not selector:
        return ""
    try:
        loc = row.locator(selector).first
        if loc.count() == 0:
            return ""
        return clean(loc.inner_text(timeout=3_000))
    except PlaywrightError:
        return ""


def _attr(row: Locator, selector: str, attr: str) -> str:
    try:
        loc = row.locator(selector).first if selector else row
        if loc.count() == 0:
            return ""
        return clean(loc.get_attribute(attr, timeout=3_000) or "")
    except PlaywrightError:
        return ""


def _href(row: Locator, link_selector: str, title_selector: str) -> str:
    for sel in (link_selector, f"{title_selector} a" if title_selector else "", title_selector, "a[href]"):
        if not sel:
            continue
        try:
            loc = row.locator(sel).first
            if loc.count() == 0:
                continue
            href = loc.get_attribute("href", timeout=3_000)
            if href:
                return href.strip()
        except PlaywrightError:
            continue
    return ""


def _wait_for_rows(session: SiteSession, cfg: ListConfig) -> int:
    """Wait for rows (or the configured empty-state). Returns the row count; raises if neither shows up."""
    page = session.page
    assert page is not None
    deadline = time.monotonic() + ROWS_TIMEOUT_MS / 1000
    count = 0
    while time.monotonic() < deadline:
        try:
            count = page.locator(cfg.row_selector).count()
        except PlaywrightError:
            count = 0   # invalid selector syntax is reported below as "selector not found"
            break
        if count or (cfg.empty_state_selector and session._visible(cfg.empty_state_selector)):
            break
        page.wait_for_timeout(250)
    if count == 0 and not (cfg.empty_state_selector and session._visible(cfg.empty_state_selector)):
        raise SelectorNotFound(
            session.platform,
            "assignment list selector not found — update site_config.py (assignments.row_selector), "
            "or set assignments.empty_state_selector if the list is really empty",
        )
    return count


def extract_assignments(session: SiteSession, cfg: ListConfig, platform: str) -> list[Assignment]:
    """Read every configured list page (following 'next page' links) into Assignment objects."""
    page = session.page
    assert page is not None
    out: dict[str, Assignment] = {}
    for url in cfg.urls:
        session.goto(url)
        for _ in range(max(1, cfg.max_pages)):
            count = _wait_for_rows(session, cfg)
            rows = page.locator(cfg.row_selector)
            for i in range(count):
                item = _read_row(rows.nth(i), cfg, platform, session)
                if item and item.id not in out:
                    out[item.id] = item
            if not cfg.next_page_selector or not session._visible(cfg.next_page_selector):
                break
            try:
                href = page.locator(cfg.next_page_selector).first.get_attribute("href")
                if href:
                    session.goto(href)
                else:
                    page.locator(cfg.next_page_selector).first.click()
                    session._settle()
            except PlaywrightError as exc:
                raise SiteNetworkError(platform, "could not open the next page of the list") from exc
    return list(out.values())


def _read_row(row: Locator, cfg: ListConfig, platform: str, session: SiteSession) -> Optional[Assignment]:
    title = _text(row, cfg.title_selector)
    if not title:
        log.info("Skipping a row without a title (title_selector may be wrong)")
        return None
    subject = _text(row, cfg.subject_selector)
    if cfg.due_selector and cfg.due_attribute:
        due_text = _attr(row, cfg.due_selector, cfg.due_attribute) or _text(row, cfg.due_selector)
    else:
        due_text = _text(row, cfg.due_selector)
    due = parse_due(due_text, cfg.date_formats, cfg.timezone)
    status_text = _text(row, cfg.status_selector)
    status = normalize_status(status_text, cfg.status_map) if cfg.status_selector else STATUS_NOT_STARTED
    href = _href(row, cfg.link_selector, cfg.title_selector)
    url = ""
    if href:
        url = session._abs(href)
    ext_id = ""
    if cfg.id_attribute:
        ext_id = _attr(row, "", cfg.id_attribute)
    if not ext_id and cfg.id_from_href_regex:
        ext_id = id_from_href(href, cfg.id_from_href_regex)
    if not ext_id:
        ext_id = stable_id(title, subject, due_text)
    a = Assignment(platform=platform, external_id=ext_id, title=title, subject=subject, due_at=due,
                   status=status, url=url)
    if due_text and due is None:
        log.info("Could not parse due date text for one assignment; date_formats in site_config.py "
                 "may need updating")
    if status_text and status == STATUS_UNKNOWN:
        log.info("Unmapped status text %r (add it to status_map in site_config.py)", status_text)
    return a
