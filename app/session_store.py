"""Browser session cookies (Playwright storage_state), encrypted at rest with Fernet.

The encryption key is kept in Windows Credential Manager, never next to the encrypted files.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

from app import paths
from app.credentials import CredentialStore

log = logging.getLogger(__name__)


class SessionStore:
    def __init__(self, credentials: CredentialStore, directory: Optional[Path] = None):
        self._credentials = credentials
        self._dir = directory

    @property
    def directory(self) -> Path:
        d = self._dir or paths.sessions_dir()
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _file(self, platform: str) -> Path:
        return self.directory / f"{platform}.session"

    def save(self, platform: str, state: dict) -> None:
        token = Fernet(self._credentials.session_key()).encrypt(json.dumps(state).encode("utf-8"))
        tmp = self._file(platform).with_suffix(".tmp")
        tmp.write_bytes(token)
        tmp.replace(self._file(platform))

    def load(self, platform: str) -> Optional[dict]:
        f = self._file(platform)
        if not f.exists():
            return None
        try:
            raw = Fernet(self._credentials.session_key()).decrypt(f.read_bytes())
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else None
        except (InvalidToken, ValueError, OSError):
            log.warning("Saved %s session could not be decrypted; it will be ignored.", platform)
            return None

    def delete(self, platform: str) -> None:
        try:
            self._file(platform).unlink(missing_ok=True)
        except OSError:
            log.warning("Could not delete the saved %s session file.", platform)

    def delete_all(self) -> None:
        for f in self.directory.glob("*.session"):
            try:
                f.unlink()
            except OSError:
                log.warning("Could not delete %s", f.name)
