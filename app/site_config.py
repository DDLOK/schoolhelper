"""Every URL and CSS selector used to read ManageBac and iMath lives in THIS file and nowhere else.

=====================================================================================
  STATUS: UNVERIFIED.  NOTHING IN THIS FILE HAS BEEN CHECKED AGAINST THE REAL SITES.
=====================================================================================

I (the developer) have not seen the real ManageBac or iMath pages, so I did not invent
selectors, URLs, API endpoints or page layouts. Every value below that the app cannot
work without is left EMPTY and marked `TODO`. While a required value is empty the app tells
you exactly which one is missing (e.g. "iMath: assignment list selector not found — update
site_config.py") instead of guessing.

How to fill it in
-----------------
For each site, open the page in your browser, press F12, use the element picker on the thing
you want, and copy a selector. Or send me ONE of these per page and I will fill it in:
  * the page URL (without any personal token in it), or
  * the page saved as HTML (Ctrl+S, "Webpage, HTML only"), or
  * a DevTools "Elements" screenshot of one row / the login form.
See README.md ("Updating site_config.py") for the exact list.

Conventions
-----------
* A selector is a normal CSS selector understood by Playwright (`text=...` and `css=...`
  engines also work).
* "Relative" selectors are searched INSIDE one row/card, not the whole page.
* An empty string means "not configured / not used". Optional fields are marked OPTIONAL.
* Paths starting with "/" are joined to the site's base URL. Full https:// URLs are also fine
  but the app refuses to type credentials into any host that is not the site's own host
  (or listed in `extra_login_hosts`).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Optional

from app.constants import PLATFORM_IMATH, PLATFORM_MANAGEBAC, STATUS_DONE, STATUS_IN_PROGRESS, STATUS_NOT_STARTED  # noqa: F401


# ----------------------------------------------------------------------------- dataclasses
@dataclass(frozen=True)
class LoginConfig:
    login_url: str = ""               # TODO (UNVERIFIED): page that shows the login form
    username_selector: str = ""       # TODO (UNVERIFIED): e-mail / username <input>
    password_selector: str = ""       # TODO (UNVERIFIED): password <input>
    submit_selector: str = ""         # TODO (UNVERIFIED): the "Sign in" button
    # Something that exists ONLY when you are logged in (e.g. the user menu / logout link).
    logged_in_selector: str = ""      # TODO (UNVERIFIED)
    # OPTIONAL: element that shows "wrong password" style messages on the login page.
    login_error_selector: str = ""
    # OPTIONAL: element that appears when a 2-step verification code is asked for.
    two_factor_selector: str = ""
    # OPTIONAL: element that appears when a captcha / "are you human" challenge is shown.
    captcha_selector: str = ""
    # Hosts besides the site's own host where the login form may legitimately live
    # (e.g. a school single-sign-on host). Credentials are ONLY ever typed on these hosts.
    extra_login_hosts: tuple[str, ...] = ()


@dataclass(frozen=True)
class ListConfig:
    """One page (or several) that lists assignments as repeated rows/cards."""

    urls: tuple[str, ...] = ()        # TODO (UNVERIFIED): path(s) or URL(s) of the list page(s)
    row_selector: str = ""            # TODO (UNVERIFIED): one assignment row / card
    # Relative to the row:
    title_selector: str = ""          # TODO (UNVERIFIED)
    subject_selector: str = ""        # class / subject name (OPTIONAL but recommended)
    due_selector: str = ""            # TODO (UNVERIFIED): element with the due date text
    due_attribute: str = ""           # OPTIONAL: read the date from this attribute (e.g. "datetime")
    status_selector: str = ""         # OPTIONAL: element with the status text
    link_selector: str = ""           # OPTIONAL: <a> to the detail page (defaults to the title's <a>)
    id_attribute: str = ""            # OPTIONAL: row attribute holding a stable id (e.g. "data-id")
    id_from_href_regex: str = ""      # OPTIONAL: regex with ONE group applied to the link href
    # Page-level:
    empty_state_selector: str = ""    # OPTIONAL: "nothing to do" message. Without it, 0 rows is
    #                                   treated as "selector not found", never as "no work".
    next_page_selector: str = ""      # OPTIONAL: "next page" link/button; empty = single page
    max_pages: int = 10
    # Date text -> datetime. strptime formats tried in order, then ISO-8601. UNVERIFIED: empty.
    date_formats: tuple[str, ...] = ()
    timezone: str = ""                # OPTIONAL IANA zone of displayed dates, e.g. "Europe/London".
    #                                   Empty = this computer's local zone.
    # Text on the page (lower-case compare) -> one of not_started / in_progress / done.
    # Anything not listed becomes "unknown". UNVERIFIED: empty.
    status_map: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class DetailConfig:
    """Optional: a task's own page (description + attachments)."""

    description_selector: str = ""    # OPTIONAL
    attachment_selector: str = ""     # OPTIONAL: <a> elements of attached files
    fetch_details: bool = True        # skipped automatically when the selectors above are empty


@dataclass(frozen=True)
class ProblemConfig:
    """iMath only: the page of one assignment that lists its problems."""

    problem_row_selector: str = ""    # TODO (UNVERIFIED): one problem block
    text_selector: str = ""           # TODO (UNVERIFIED): relative; the problem statement
    image_selector: str = ""          # OPTIONAL: relative; <img> elements inside the problem
    problem_id_attribute: str = ""    # OPTIONAL: row attribute with a stable id
    empty_state_selector: str = ""    # OPTIONAL
    max_images_per_problem: int = 6


@dataclass(frozen=True)
class SiteConfig:
    platform: str
    base_url: str = ""                # may contain {subdomain}
    login: LoginConfig = field(default_factory=LoginConfig)
    assignments: ListConfig = field(default_factory=ListConfig)
    detail: DetailConfig = field(default_factory=DetailConfig)
    problems: ProblemConfig = field(default_factory=ProblemConfig)
    # The browser is kept read-only: every non-GET request is aborted once logged in.
    # List here (regex, matched against the full URL) any POST that is needed just to READ
    # data (e.g. a search/list endpoint). Empty = no exceptions. UNVERIFIED: empty.
    read_only_allowed_post_url_patterns: tuple[str, ...] = ()

    def resolve_base_url(self, subdomain: str = "") -> str:
        base = self.base_url.strip()
        if "{subdomain}" in base:
            if not subdomain:
                return ""
            base = base.replace("{subdomain}", subdomain.strip())
        return base.rstrip("/")


# ------------------------------------------------------------------------------ the sites
# ManageBac ---------------------------------------------------------------------------
# base_url: ManageBac schools are normally reached at "<school-subdomain>.<domain>". The
# subdomain is what you type in Settings. The DOMAIN part below is my expectation, NOT
# confirmed against your school's real address -> UNVERIFIED, please check the address bar
# when you are logged in and tell me if it differs (e.g. a regional domain).
MANAGEBAC = SiteConfig(
    platform=PLATFORM_MANAGEBAC,
    base_url="https://{subdomain}.managebac.com",   # UNVERIFIED (domain part)
    login=LoginConfig(
        login_url="",                  # TODO (UNVERIFIED)
        username_selector="",          # TODO (UNVERIFIED)
        password_selector="",          # TODO (UNVERIFIED)
        submit_selector="",            # TODO (UNVERIFIED)
        logged_in_selector="",         # TODO (UNVERIFIED)
    ),
    assignments=ListConfig(
        urls=(),                       # TODO (UNVERIFIED): the "tasks / assignments" page(s)
        row_selector="",               # TODO (UNVERIFIED)
        title_selector="",             # TODO (UNVERIFIED)
        subject_selector="",           # TODO (UNVERIFIED)
        due_selector="",               # TODO (UNVERIFIED)
        status_selector="",
        date_formats=(),               # TODO (UNVERIFIED): e.g. how the due date is printed
        status_map={},                 # TODO (UNVERIFIED): map the site's status words
    ),
    detail=DetailConfig(
        description_selector="",       # TODO (UNVERIFIED)
        attachment_selector="",        # TODO (UNVERIFIED)
    ),
)

# iMath --------------------------------------------------------------------------------
# base_url: I do not know which iMath site/address you use, so it is empty. TODO.
IMATH = SiteConfig(
    platform=PLATFORM_IMATH,
    base_url="",                       # TODO (UNVERIFIED): e.g. the site's https://... address
    login=LoginConfig(
        login_url="",                  # TODO (UNVERIFIED)
        username_selector="",          # TODO (UNVERIFIED)
        password_selector="",          # TODO (UNVERIFIED)
        submit_selector="",            # TODO (UNVERIFIED)
        logged_in_selector="",         # TODO (UNVERIFIED)
    ),
    assignments=ListConfig(
        urls=(),                       # TODO (UNVERIFIED): the "open assignments" page(s)
        row_selector="",               # TODO (UNVERIFIED)
        title_selector="",             # TODO (UNVERIFIED)
        subject_selector="",
        due_selector="",               # TODO (UNVERIFIED)
        status_selector="",
        link_selector="",              # TODO (UNVERIFIED): link to the assignment's problem page
        date_formats=(),
        status_map={},
    ),
    problems=ProblemConfig(
        problem_row_selector="",       # TODO (UNVERIFIED)
        text_selector="",              # TODO (UNVERIFIED)
        image_selector="",
    ),
)

SITE_CONFIGS: dict[str, SiteConfig] = {
    PLATFORM_MANAGEBAC: MANAGEBAC,
    PLATFORM_IMATH: IMATH,
}


# ------------------------------------------------------------------------ completeness checks
def missing_for_login(cfg: SiteConfig) -> list[str]:
    out = []
    if not cfg.base_url.strip():
        out.append("base_url")
    for name in ("login_url", "username_selector", "password_selector", "submit_selector",
                 "logged_in_selector"):
        if not getattr(cfg.login, name).strip():
            out.append(f"login.{name}")
    return out


def missing_for_assignments(cfg: SiteConfig) -> list[str]:
    out = []
    a = cfg.assignments
    if not a.urls:
        out.append("assignments.urls")
    for name in ("row_selector", "title_selector", "due_selector"):
        if not getattr(a, name).strip():
            out.append(f"assignments.{name}")
    return out


def missing_for_problems(cfg: SiteConfig) -> list[str]:
    out = []
    p = cfg.problems
    for name in ("problem_row_selector", "text_selector"):
        if not getattr(p, name).strip():
            out.append(f"problems.{name}")
    if not cfg.assignments.link_selector.strip():
        out.append("assignments.link_selector")
    return out


def with_overrides(cfg: SiteConfig, **changes) -> SiteConfig:
    """Return a modified copy (used by tests that point the scraper at a local fake site)."""
    return replace(cfg, **changes)


def get_config(platform: str) -> Optional[SiteConfig]:
    return SITE_CONFIGS.get(platform)
