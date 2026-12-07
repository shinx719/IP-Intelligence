"""Отсутствие утечки API-ключа: настройки, SQLite, журналы, экспорт, сообщения об ошибках."""

import logging

import keyring

from app.api.client import AbuseIPDBClient
from app.core.logging_setup import register_secret, setup_logging
from app.core.paths import log_dir, settings_path
from app.core.settings import Settings
from app.database.repository import Repository
from app.exporters import export_results
from app.services import secrets
from app.services.checker import CheckEngine, EngineConfig
from tests.mock_api import VALID_KEY


def test_key_stored_only_in_keyring(isolated_home):
    secrets.set_api_key(VALID_KEY)
    assert secrets.get_api_key() == VALID_KEY
    assert keyring.get_password(secrets.SERVICE, secrets.USERNAME) == VALID_KEY
    Settings().save(settings_path())
    assert VALID_KEY not in settings_path().read_text(encoding="utf-8")
    secrets.delete_api_key()
    assert secrets.get_api_key() is None


def test_invalid_key_format_rejected():
    for bad in ("", "short", "with space" * 5, "ключ" * 10):
        try:
            secrets.set_api_key(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad!r}")


def test_log_redaction(isolated_home):
    setup_logging(log_dir())
    register_secret(VALID_KEY)
    logging.getLogger("test").error("header Key=%s", VALID_KEY)
    for handler in logging.getLogger().handlers:
        handler.flush()
    content = (log_dir() / "ip-intelligence.log").read_text(encoding="utf-8")
    assert "header Key=***" in content and VALID_KEY not in content


async def test_no_key_in_db_logs_or_exports(isolated_home, db_file, mock_api, tmp_path):
    setup_logging(log_dir())
    secrets.set_api_key(VALID_KEY)
    repo = Repository.open(db_file)
    mock_api.behaviors["1.1.1.1"] = [422]
    sid = repo.create_session("s", ["8.8.8.8", "1.1.1.1", "9.9.9.9"], max_age_days=90, verbose=True, demo=False)
    async with AbuseIPDBClient(secrets.get_api_key(), base_url=mock_api.base_url) as client:
        await CheckEngine(db_file, sid, client, EngineConfig()).run()
    async with AbuseIPDBClient("x" * 80, base_url=mock_api.base_url) as bad:
        sid2 = repo.create_session("s2", ["8.8.4.4"], max_age_days=90, verbose=True, demo=False)
        register_secret("x" * 80)
        await CheckEngine(db_file, sid2, bad, EngineConfig()).run()
    results = repo.session_results(sid) + repo.session_results(sid2)
    for fmt in ("xlsx", "csv", "json", "txt"):
        export_results(fmt, tmp_path / f"out.{fmt}", results)
    repo.close()
    for handler in logging.getLogger().handlers:
        handler.flush()
    files = [p for p in isolated_home.rglob("*") if p.is_file()] + list(tmp_path.glob("out.*"))
    assert any(p.suffix == ".sqlite3" for p in files)
    for path in files:
        data = path.read_bytes()
        assert VALID_KEY.encode() not in data, path
        assert b"x" * 80 not in data, path
