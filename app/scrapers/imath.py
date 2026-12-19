"""iMath reader. READ-ONLY: never types into or submits anything on the site.

The user types answers into this app (the Check box), never into iMath. All URLs/selectors
come from site_config.IMATH (UNVERIFIED until you fill them in).
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from playwright.sync_api import Error as PlaywrightError

from app import paths
from app.constants import PLATFORM_IMATH, STATUS_DONE
from app.errors import NotConfigured, SelectorNotFound, SiteError
from app.models import Assignment, ImathProblem
from app.scrapers.base import SiteSession
from app.scrapers.common import extract_assignments
from app.scrapers.parsing import clean, stable_id
from app.site_config import missing_for_assignments, missing_for_problems

log = logging.getLogger(__name__)

_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp",
        "image/svg+xml": ".svg"}
MAX_ASSIGNMENTS_WITH_PROBLEMS = 40


@dataclass
class ImathResult:
    assignments: list[Assignment]
    problems: dict[str, list[ImathProblem]] = field(default_factory=dict)   # assignment id -> problems
    warnings: list[str] = field(default_factory=list)


def fetch_all(session: SiteSession, progress: Optional[Callable[[str], None]] = None,
              images_dir: Optional[Path] = None) -> ImathResult:
    say = progress or (lambda _m: None)
    cfg = session.cfg
    missing = missing_for_assignments(cfg)
    if missing:
        raise NotConfigured(PLATFORM_IMATH, "the assignment list is not configured yet — fill in "
                                            "site_config.py: " + ", ".join(missing))
    say("iMath: logging in…")
    session.ensure_logged_in()
    say("iMath: reading assignments…")
    assignments = extract_assignments(session, cfg.assignments, PLATFORM_IMATH)
    result = ImathResult(assignments=assignments)

    prob_missing = missing_for_problems(cfg)
    if prob_missing:
        result.warnings.append("iMath: problem pages are not configured yet (site_config.py: "
                               + ", ".join(prob_missing) + "); assignments were loaded without problems.")
        session.save_session()
        return result

    todo = [a for a in assignments if a.url and a.status != STATUS_DONE][:MAX_ASSIGNMENTS_WITH_PROBLEMS]
    out_dir = images_dir or paths.images_dir()
    for n, a in enumerate(todo, 1):
        say(f"iMath: reading problems ({n}/{len(todo)})…")
        try:
            result.problems[a.id] = _read_problems(session, a, out_dir)
        except SelectorNotFound as exc:
            result.warnings.append(exc.user_message)
        except (SiteError, PlaywrightError) as exc:
            log.info("Could not read problems for one assignment: %s", type(exc).__name__)
            result.warnings.append(f"iMath: could not read the problems of “{a.title}”.")
    session.save_session()
    return result


def _read_problems(session: SiteSession, a: Assignment, images_dir: Path) -> list[ImathProblem]:
    cfg = session.cfg.problems
    page = session.page
    assert page is not None
    session.goto(a.url)
    page.wait_for_timeout(300)
    rows = page.locator(cfg.problem_row_selector)
    count = rows.count()
    if count == 0:
        if cfg.empty_state_selector and session._visible(cfg.empty_state_selector):
            return []
        raise SelectorNotFound(PLATFORM_IMATH, f"problem list selector not found on “{a.title}” — "
                                               "update site_config.py (problems.problem_row_selector)")
    problems: list[ImathProblem] = []
    for i in range(count):
        row = rows.nth(i)
        try:
            text_loc = row.locator(cfg.text_selector).first
            text = clean(text_loc.inner_text(timeout=4_000)) if text_loc.count() else ""
        except PlaywrightError:
            text = ""
        ext_id = ""
        if cfg.problem_id_attribute:
            try:
                ext_id = clean(row.get_attribute(cfg.problem_id_attribute, timeout=2_000) or "")
            except PlaywrightError:
                ext_id = ""
        images = _save_images(session, row, images_dir) if cfg.image_selector else []
        if not text and not images:
            continue
        problems.append(ImathProblem(assignment_id=a.id, position=len(problems) + 1,
                                     text=text, ext_id=ext_id or stable_id(a.id, str(i), text), images=images))
    if not problems:
        raise SelectorNotFound(PLATFORM_IMATH, f"problem text selector found nothing on “{a.title}” — "
                                               "update site_config.py (problems.text_selector)")
    return problems


def _save_images(session: SiteSession, row, images_dir: Path) -> list[str]:
    cfg = session.cfg.problems
    paths_out: list[str] = []
    try:
        imgs = row.locator(cfg.image_selector)
        n = min(imgs.count(), cfg.max_images_per_problem)
        for i in range(n):
            src = imgs.nth(i).get_attribute("src") or ""
            if not src or src.startswith("data:"):
                continue
            url = session._abs(src)
            got = session.download_image(url)
            if got is None:
                continue
            body, ctype = got
            ext = _EXT.get(ctype)
            if ext is None:
                continue
            images_dir.mkdir(parents=True, exist_ok=True)
            dest = images_dir / (hashlib.sha1(url.encode("utf-8")).hexdigest()[:20] + ext)
            dest.write_bytes(body)
            paths_out.append(str(dest))
    except PlaywrightError:
        pass
    return paths_out
