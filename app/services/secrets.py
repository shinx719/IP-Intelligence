"""Хранение API-ключа в защищённом хранилище ОС (Windows Credential Manager через keyring).

Ключ не записывается в файлы настроек, SQLite, журналы или экспорт.
"""

from __future__ import annotations

import logging
import re
import sys

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from app.core.logging_setup import register_secret

log = logging.getLogger(__name__)

SERVICE = "IP-Intelligence"
USERNAME = "abuseipdb-api-key"
_KEY_RE = re.compile(r"^[A-Za-z0-9]{20,200}$")


def _ensure_backend() -> None:
    """В собранном EXE автообнаружение backend-ов keyring может не сработать — задаём явно."""
    if sys.platform != "win32":
        return
    current = keyring.get_keyring()
    name = type(current).__module__
    if "Windows" in name or "testing" in name or "tests" in name:
        return
    if "fail" in name or "chainer" in name or getattr(sys, "frozen", False):
        from keyring.backends.Windows import WinVaultKeyring

        keyring.set_keyring(WinVaultKeyring())


def is_valid_key_format(key: str) -> bool:
    return bool(_KEY_RE.match(key or ""))


def get_api_key() -> str | None:
    _ensure_backend()
    try:
        key = keyring.get_password(SERVICE, USERNAME)
    except KeyringError as exc:
        log.error("Не удалось прочитать ключ из хранилища: %s", type(exc).__name__)
        return None
    register_secret(key)
    return key or None


def set_api_key(key: str) -> None:
    key = key.strip()
    if not is_valid_key_format(key):
        raise ValueError("Ключ должен состоять из латинских букв и цифр (20–200 символов)")
    _ensure_backend()
    register_secret(key)
    keyring.set_password(SERVICE, USERNAME, key)


def delete_api_key() -> None:
    _ensure_backend()
    try:
        keyring.delete_password(SERVICE, USERNAME)
    except PasswordDeleteError:
        pass
