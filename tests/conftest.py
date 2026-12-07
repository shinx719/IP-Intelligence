from __future__ import annotations

import keyring
import pytest
from aiohttp.test_utils import TestServer
from keyring.backend import KeyringBackend

from tests.mock_api import MockAbuseIPDB


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        self.store.pop((service, username), None)


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Каждый тест — с собственной папкой данных и памятью вместо Credential Manager."""
    home = tmp_path / "home"
    monkeypatch.setenv("IPINTEL_HOME", str(home))
    backend = MemoryKeyring()
    previous = keyring.get_keyring()
    keyring.set_keyring(backend)
    yield home
    keyring.set_keyring(previous)


@pytest.fixture
def db_file(isolated_home):
    from app.core.paths import db_path

    return db_path()


@pytest.fixture
async def mock_api():
    mock = MockAbuseIPDB()
    server = TestServer(mock.app())
    await server.start_server()
    mock.base_url = str(server.make_url("/api/v2"))
    yield mock
    await server.close()
