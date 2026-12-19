"""Typed access to app settings stored in SQLite."""

from __future__ import annotations

from dataclasses import dataclass

from app.db import Database

DEFAULTS = {
    "theme": "dark",                  # "dark" | "light"
    "notifications": "1",
    "auto_sync": "0",
    "sync_interval_minutes": "30",
    "remember_me": "0",
}

MIN_SYNC_MINUTES = 5
MAX_SYNC_MINUTES = 24 * 60


@dataclass(frozen=True)
class SettingsSnapshot:
    theme: str
    notifications: bool
    auto_sync: bool
    sync_interval_minutes: int
    remember_me: bool


class Settings:
    def __init__(self, db: Database):
        self._db = db

    def _get(self, key: str) -> str:
        value = self._db.get_setting(key)
        return DEFAULTS[key] if value is None else value

    def get_bool(self, key: str) -> bool:
        return self._get(key) == "1"

    def set_bool(self, key: str, value: bool) -> None:
        self._db.set_setting(key, "1" if value else "0")

    @property
    def theme(self) -> str:
        return self._get("theme") if self._get("theme") in ("dark", "light") else "dark"

    @theme.setter
    def theme(self, value: str) -> None:
        self._db.set_setting("theme", value if value in ("dark", "light") else "dark")

    @property
    def sync_interval_minutes(self) -> int:
        try:
            n = int(self._get("sync_interval_minutes"))
        except ValueError:
            n = int(DEFAULTS["sync_interval_minutes"])
        return max(MIN_SYNC_MINUTES, min(MAX_SYNC_MINUTES, n))

    @sync_interval_minutes.setter
    def sync_interval_minutes(self, value: int) -> None:
        value = max(MIN_SYNC_MINUTES, min(MAX_SYNC_MINUTES, int(value)))
        self._db.set_setting("sync_interval_minutes", str(value))

    @property
    def notifications(self) -> bool:
        return self.get_bool("notifications")

    @notifications.setter
    def notifications(self, value: bool) -> None:
        self.set_bool("notifications", value)

    @property
    def auto_sync(self) -> bool:
        return self.get_bool("auto_sync")

    @auto_sync.setter
    def auto_sync(self, value: bool) -> None:
        self.set_bool("auto_sync", value)

    @property
    def remember_me(self) -> bool:
        return self.get_bool("remember_me")

    @remember_me.setter
    def remember_me(self, value: bool) -> None:
        self.set_bool("remember_me", value)

    def snapshot(self) -> SettingsSnapshot:
        return SettingsSnapshot(self.theme, self.notifications, self.auto_sync,
                                self.sync_interval_minutes, self.remember_me)
