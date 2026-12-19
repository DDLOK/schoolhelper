"""Where the app keeps its files. Tests override the location with the <APP_ID>_HOME env var."""

from __future__ import annotations

import os
from pathlib import Path

from app.constants import APP_NAME, DATA_DIR_ENV


def data_dir() -> Path:
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        base = Path(override)
    else:
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) / APP_NAME if appdata else Path.home() / f".{APP_NAME.lower()}"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _sub(name: str) -> Path:
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> Path:
    return data_dir() / "cache.sqlite3"


def sessions_dir() -> Path:
    return _sub("sessions")


def images_dir() -> Path:
    return _sub("images")


def logs_dir() -> Path:
    return _sub("logs")
