"""Runs a platform sync end to end and turns every failure into a plain message (never an exception).

The cache is only replaced after a fully successful read, so a failed sync keeps the old (offline) data.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, Mapping, Optional

from app.constants import ALL_PLATFORMS, PLATFORM_LABELS, PLATFORM_MANAGEBAC
from app.credentials import CredentialStore, SiteCredentials
from app.db import Database
from app.errors import (
    ChallengeRequired,
    KeyringUnavailable,
    LoginFailed,
    ManualLoginAborted,
    NotConfigured,
    SiteError,
)
from app.scrapers import homework
from app.scrapers.base import SiteSession
from app.session_store import SessionStore
from app.site_config import SITE_CONFIGS, SiteConfig, missing_for_assignments, missing_for_login

log = logging.getLogger(__name__)

Progress = Callable[[str], None]


@dataclass
class SyncOutcome:
    platform: str
    ok: bool
    message: str
    count: int = 0
    needs_manual_login: bool = False     # GUI offers "Log in in a browser window"
    warnings: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return PLATFORM_LABELS.get(self.platform, self.platform)


class SyncService:
    def __init__(self, db: Database, credentials: CredentialStore, sessions: SessionStore,
                 configs: Optional[Mapping[str, SiteConfig]] = None):
        self.db = db
        self.credentials = credentials
        self.sessions = sessions
        self.configs = dict(configs or SITE_CONFIGS)

    # ------------------------------------------------------------------ helpers
    def _creds(self, platform: str, *, required: bool) -> Optional[SiteCredentials]:
        creds = self.credentials.get(platform)
        if creds is None and required:
            raise NotConfigured(platform, "no account saved — add it in Settings")
        return creds

    @staticmethod
    def _precheck(platform: str, cfg: SiteConfig) -> None:
        """Fail fast (before any browser starts) when site_config.py still has TODO values."""
        missing = missing_for_login(cfg) + missing_for_assignments(cfg)
        if missing:
            raise NotConfigured(platform, "not configured yet — fill in site_config.py: " + ", ".join(missing))

    def _record(self, outcome: SyncOutcome) -> SyncOutcome:
        try:
            self.db.set_sync_state(outcome.platform, outcome.ok, outcome.message)
        except Exception:
            log.exception("Could not record sync state")
        return outcome

    # --------------------------------------------------------------------- sync
    def sync_platform(self, platform: str, *, headless: bool = True, progress: Optional[Progress] = None,
                      should_cancel: Optional[Callable[[], bool]] = None) -> SyncOutcome:
        label = PLATFORM_LABELS.get(platform, platform)
        try:
            cfg = self.configs[platform]
            creds = self._creds(platform, required=True)
            self._precheck(platform, cfg)
            with SiteSession(cfg, creds, self.sessions, headless=headless, should_cancel=should_cancel) as session:
                items = homework.fetch_assignments(session, progress)
                self.db.replace_assignments(platform, items)
                word = "assignment" if len(items) == 1 else "assignments"
                return self._record(SyncOutcome(platform, True, f"{label}: {len(items)} {word} found",
                                                count=len(items)))
        except ChallengeRequired as exc:
            return self._record(SyncOutcome(platform, False, exc.user_message, needs_manual_login=True))
        except LoginFailed as exc:
            self.sessions.delete(platform)   # stale cookies must not mask the real problem
            return self._record(SyncOutcome(platform, False, exc.user_message))
        except SiteError as exc:
            return self._record(SyncOutcome(platform, False, exc.user_message))
        except KeyringUnavailable as exc:
            return self._record(SyncOutcome(platform, False, f"{label}: {exc}"))
        except Exception:
            log.exception("Unexpected error while syncing %s", platform)
            return self._record(SyncOutcome(platform, False,
                                            f"{label}: unexpected error — see the log file for details"))

    def sync_all(self, platforms=ALL_PLATFORMS, *, headless: bool = True, progress: Optional[Progress] = None,
                 should_cancel: Optional[Callable[[], bool]] = None) -> list[SyncOutcome]:
        outcomes = []
        for p in platforms:
            if should_cancel and should_cancel():
                break
            if self.credentials.get(p) is None:
                continue   # platform not set up: silently skipped, not an error
            outcomes.append(self.sync_platform(p, headless=headless, progress=progress,
                                               should_cancel=should_cancel))
        return outcomes

    # ------------------------------------------------------------------ add account
    def verify_login(self, platform: str, creds: SiteCredentials, *, headless: bool = True,
                     progress: Optional[Progress] = None,
                     should_cancel: Optional[Callable[[], bool]] = None) -> SyncOutcome:
        """Log in with `creds` and keep them ONLY if the site accepts them (the "Add account" window).

        Nothing is written to Credential Manager before the login worked. The details are typed only on the
        site's own login pages (the same rule as every other login). Never raises.
        """
        label = PLATFORM_LABELS.get(platform, platform)
        try:
            cfg = self.configs[platform]
            missing = missing_for_login(cfg)
            if missing:
                raise NotConfigured(platform, "login is not configured yet — fill in site_config.py: "
                                    + ", ".join(missing))
            self.sessions.delete(platform)           # cookies of a previous account must not hide a wrong password
            if progress:
                progress(f"{label}: logging in…")
            with SiteSession(cfg, creds, self.sessions, headless=headless, should_cancel=should_cancel) as session:
                session.ensure_logged_in()
                session.save_session()
            self.credentials.set(platform, creds)
            return self._record(SyncOutcome(platform, True, f"{label}: logged in — account added"))
        except ChallengeRequired as exc:
            return SyncOutcome(platform, False, exc.user_message, needs_manual_login=True)
        except SiteError as exc:
            return SyncOutcome(platform, False, exc.user_message)
        except KeyringUnavailable as exc:
            return SyncOutcome(platform, False, f"{label}: {exc}")
        except Exception:
            log.exception("Unexpected error while adding %s", platform)
            return SyncOutcome(platform, False, f"{label}: unexpected error — see the log file for details")

    # ------------------------------------------------------------- manual login
    def manual_login(self, platform: str, *, should_cancel: Optional[Callable[[], bool]] = None,
                     progress: Optional[Progress] = None) -> SyncOutcome:
        """Open a visible browser, let the user finish login (2FA/captcha) and keep the cookies."""
        label = PLATFORM_LABELS.get(platform, platform)
        try:
            cfg = self.configs[platform]
            creds = self._creds(platform, required=False)
            if creds is None and platform == PLATFORM_MANAGEBAC:
                raise NotConfigured(platform, "enter the school subdomain in Settings first")
            if progress:
                progress(f"{label}: a browser window is open — finish logging in there…")
            with SiteSession(cfg, creds, self.sessions, headless=False, should_cancel=should_cancel) as session:
                session.manual_login()
            return SyncOutcome(platform, True, f"{label}: logged in — the session was saved")
        except ManualLoginAborted as exc:
            return SyncOutcome(platform, False, exc.user_message)
        except SiteError as exc:
            return SyncOutcome(platform, False, exc.user_message)
        except KeyringUnavailable as exc:
            return SyncOutcome(platform, False, f"{label}: {exc}")
        except Exception:
            log.exception("Unexpected error during manual login for %s", platform)
            return SyncOutcome(platform, False, f"{label}: unexpected error — see the log file for details")
