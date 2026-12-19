"""Shared fixtures. Nothing here touches the network, the real Credential Manager or the real data folder."""

from __future__ import annotations

import pytest
import keyring
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        if (service, username) not in self.store:
            raise PasswordDeleteError("not found")
        del self.store[(service, username)]


@pytest.fixture()
def memory_keyring():
    previous = keyring.get_keyring()
    backend = MemoryKeyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(previous)


@pytest.fixture()
def data_home(tmp_path, monkeypatch):
    from app.constants import DATA_DIR_ENV
    monkeypatch.setenv(DATA_DIR_ENV, str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture()
def db(data_home):
    from app.db import Database
    return Database()
