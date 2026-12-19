"""Errors the site modules raise. The GUI shows `user_message` as-is; nothing here ever crashes the app."""

from __future__ import annotations

from app.constants import PLATFORM_LABELS


class SiteError(Exception):
    """Base class. `platform` is a key from PLATFORM_LABELS."""

    def __init__(self, platform: str, detail: str):
        self.platform = platform
        self.detail = detail
        super().__init__(self.user_message)

    @property
    def label(self) -> str:
        return PLATFORM_LABELS.get(self.platform, self.platform)

    @property
    def user_message(self) -> str:
        return f"{self.label}: {self.detail}"


class NotConfigured(SiteError):
    """site_config.py still has TODO values, or credentials were never entered."""


class LoginFailed(SiteError):
    pass


class ChallengeRequired(SiteError):
    """2FA or a captcha is on screen: a visible browser window is needed."""


class SelectorNotFound(SiteError):
    pass


class SiteNetworkError(SiteError):
    pass


class ManualLoginAborted(SiteError):
    pass


class KeyringUnavailable(Exception):
    """Windows Credential Manager could not be used."""


# Messages that ask for a manual login contain this phrase; the GUI looks for it to offer the right button.
MANUAL_LOGIN_PHRASE = "Log in in a browser window"
