"""Bundles the app's long-lived services so the GUI passes one object around."""

from __future__ import annotations

from dataclasses import dataclass

from app.credentials import CredentialStore
from app.db import Database
from app.services.sync import SyncService
from app.session_store import SessionStore
from app.settings import Settings


@dataclass
class AppContext:
    db: Database
    settings: Settings
    credentials: CredentialStore
    sessions: SessionStore
    sync: SyncService

    @staticmethod
    def create() -> "AppContext":
        db = Database()
        creds = CredentialStore()
        sessions = SessionStore(creds)
        return AppContext(db=db, settings=Settings(db), credentials=creds, sessions=sessions,
                          sync=SyncService(db, creds, sessions))
