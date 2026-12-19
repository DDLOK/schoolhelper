"""Pure helpers that turn scraped text into dates / statuses / ids. No browser needed, fully unit-tested."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, time, timezone
from typing import Mapping, Optional, Sequence

import logging

from app.constants import STATUS_UNKNOWN

log = logging.getLogger(__name__)

try:  # zoneinfo needs the `tzdata` package on Windows
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore
    ZoneInfoNotFoundError = Exception  # type: ignore

_WS = re.compile(r"\s+")
_TIME_DIRECTIVES = ("%H", "%I", "%M", "%S", "%p", "%f", "%X", "%c")


def clean(text: Optional[str]) -> str:
    """Collapse all whitespace (incl. non-breaking spaces) and strip."""
    if not text:
        return ""
    return _WS.sub(" ", text.replace("\xa0", " ")).strip()


def _localize(naive: datetime, tz_name: str) -> datetime:
    if tz_name.upper() == "UTC":
        return naive.replace(tzinfo=timezone.utc)
    if tz_name and ZoneInfo is not None:
        try:
            return naive.replace(tzinfo=ZoneInfo(tz_name)).astimezone(timezone.utc)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            log.warning("Unknown timezone %r in site_config.py; using this computer's local zone", tz_name)
    return naive.astimezone().astimezone(timezone.utc)   # naive -> local zone -> UTC


def parse_due(text: Optional[str], formats: Sequence[str] = (), tz_name: str = "") -> Optional[datetime]:
    """Parse a due-date string into an aware UTC datetime, or None if it cannot be understood.

    * `formats` are strptime patterns (from site_config); ISO-8601 is the fallback.
    * A date without a time of day is treated as the END of that day (23:59), so an
      assignment "due on the 5th" is not shown as overdue on the 5th itself.
    * Returns None instead of guessing when nothing matches.
    """
    s = clean(text)
    if not s:
        return None
    for fmt in formats:
        try:
            parsed = datetime.strptime(s, fmt)
        except ValueError:
            continue
        if not any(d in fmt for d in _TIME_DIRECTIVES):
            parsed = datetime.combine(parsed.date(), time(23, 59))
        return _localize(parsed, tz_name)
    try:
        iso = datetime.fromisoformat(s)
    except ValueError:
        return None
    date_only = len(s) <= 10
    if date_only:
        iso = datetime.combine(iso.date(), time(23, 59))
    if iso.tzinfo is not None:
        return iso.astimezone(timezone.utc)
    return _localize(iso, tz_name)


def normalize_status(text: Optional[str], status_map: Mapping[str, str]) -> str:
    """Map the site's status wording to our fixed vocabulary; unknown wording stays 'unknown'."""
    key = clean(text).lower()
    if not key:
        return STATUS_UNKNOWN
    lowered = {clean(k).lower(): v for k, v in status_map.items()}
    return lowered.get(key, STATUS_UNKNOWN)


def stable_id(*parts: str) -> str:
    """A deterministic id for rows that have no id on the page (hash of title/subject/due)."""
    joined = "\x1f".join(clean(p).lower() for p in parts)
    return "h" + hashlib.sha1(joined.encode("utf-8")).hexdigest()[:16]


def id_from_href(href: str, pattern: str) -> str:
    """First capture group of `pattern` applied to `href`, or '' when it does not match."""
    if not href or not pattern:
        return ""
    try:
        m = re.search(pattern, href)
    except re.error:
        return ""
    if not m:
        return ""
    return m.group(1) if m.groups() else m.group(0)


def host_of(url: str) -> str:
    from urllib.parse import urlsplit
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
