"""Saved site logins live only in the Windows Credential Manager (via `keyring`), under the app's name."""

from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from typing import Optional

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from app.constants import ALL_PLATFORMS, KEYRING_SERVICE
from app.errors import KeyringUnavailable
from app.logging_setup import register_secret

_SESSION_KEY = "session_encryption_key"
_REMEMBER_TOKEN = "remember_me_token"


@dataclass
class SiteCredentials:
    username: str                 # ManageBac: e-mail; iMath: login name
    password: str
    subdomain: str = ""           # ManageBac school subdomain (empty for iMath)
    student_username: str = ""    # iMath only: the second (student) login after the portal login
    student_password: str = ""

    def __repr__(self) -> str:    # never print the password
        return (f"SiteCredentials(username={self.username!r}, subdomain={self.subdomain!r}, password=***, "
                f"student_username={self.student_username!r}, student_password=***)")


class CredentialStore:
    def __init__(self, service: str = KEYRING_SERVICE):
        self.service = service

    # --- raw access ---------------------------------------------------------------------------
    def _get(self, name: str) -> Optional[str]:
        try:
            return keyring.get_password(self.service, name)
        except KeyringError as exc:
            raise KeyringUnavailable(f"Windows Credential Manager is not available: {exc}") from exc

    def _set(self, name: str, value: str) -> None:
        try:
            keyring.set_password(self.service, name, value)
        except KeyringError as exc:
            raise KeyringUnavailable(f"Could not save to Windows Credential Manager: {exc}") from exc

    def _delete(self, name: str) -> None:
        try:
            keyring.delete_password(self.service, name)
        except PasswordDeleteError:
            pass
        except KeyringError as exc:
            raise KeyringUnavailable(f"Could not delete from Windows Credential Manager: {exc}") from exc

    # --- site logins --------------------------------------------------------------------------
    def get(self, platform: str) -> Optional[SiteCredentials]:
        raw = self._get(platform)
        if not raw:
            return None
        try:
            data = json.loads(raw)
            creds = SiteCredentials(
                username=data.get("username", ""), password=data.get("password", ""),
                subdomain=data.get("subdomain", ""), student_username=data.get("student_username", ""),
                student_password=data.get("student_password", ""),
            )
        except (ValueError, TypeError, AttributeError):
            return None
        register_secret(creds.password)
        register_secret(creds.student_password)
        return creds

    def set(self, platform: str, creds: SiteCredentials) -> None:
        register_secret(creds.password)
        register_secret(creds.student_password)
        self._set(platform, json.dumps(asdict(creds)))

    def delete(self, platform: str) -> None:
        self._delete(platform)

    def has(self, platform: str) -> bool:
        return self.get(platform) is not None

    # --- key that encrypts the saved browser sessions ------------------------------------------
    def session_key(self) -> bytes:
        from cryptography.fernet import Fernet

        existing = self._get(_SESSION_KEY)
        if existing:
            return existing.encode("ascii")
        key = Fernet.generate_key()
        self._set(_SESSION_KEY, key.decode("ascii"))
        return key

    # --- 'remember me' token ------------------------------------------------------------------
    def get_remember_token(self) -> Optional[str]:
        return self._get(_REMEMBER_TOKEN)

    def set_remember_token(self, token: str) -> None:
        register_secret(token)
        self._set(_REMEMBER_TOKEN, token)

    def delete_remember_token(self) -> None:
        self._delete(_REMEMBER_TOKEN)

    # --- everything ---------------------------------------------------------------------------
    def delete_all(self) -> None:
        for name in (*ALL_PLATFORMS, _SESSION_KEY, _REMEMBER_TOKEN):
            self._delete(name)
