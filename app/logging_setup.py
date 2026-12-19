"""File logging with a secret scrubber: any registered secret is replaced by *** in every log record."""

from __future__ import annotations

import logging
import threading
from logging.handlers import RotatingFileHandler

from app.constants import APP_ID
from app.paths import logs_dir

_lock = threading.Lock()
_secrets: set[str] = set()


def register_secret(value: str) -> None:
    """Remember a password/token so it can never appear in a log line."""
    if value and len(value) >= 3:
        with _lock:
            _secrets.add(value)


def forget_secrets() -> None:
    with _lock:
        _secrets.clear()


def scrub(text: str) -> str:
    with _lock:
        values = sorted(_secrets, key=len, reverse=True)
    for s in values:
        text = text.replace(s, "***")
    return text


class _ScrubFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001 - a broken format string must not break logging
            return True
        scrubbed = scrub(msg)
        if scrubbed != msg:
            record.msg = scrubbed
            record.args = ()
        return True


def setup_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger()
    if any(getattr(h, "_unbeatable", False) for h in root.handlers):
        return
    handler = RotatingFileHandler(
        logs_dir() / f"{APP_ID}.log", maxBytes=512_000, backupCount=2, encoding="utf-8"
    )
    handler._unbeatable = True  # type: ignore[attr-defined]
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(_ScrubFilter())
    root.addHandler(handler)
    root.setLevel(level)
    # Third-party debug chatter can include request bodies; keep it quiet.
    for noisy in ("urllib3", "asyncio", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
