"""Пути к ресурсам приложения и к пользовательским данным."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "IP-Intelligence"


def resource_dir() -> Path:
    """Каталог с ресурсами: корень проекта или распакованный bundle PyInstaller."""
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle)
    return Path(__file__).resolve().parents[2]


def assets_dir() -> Path:
    return resource_dir() / "assets"


def data_dir() -> Path:
    """Каталог пользовательских данных (%LOCALAPPDATA%\\IP-Intelligence).

    Переменная окружения IPINTEL_HOME переопределяет путь (используется в тестах).
    """
    override = os.environ.get("IPINTEL_HOME")
    if override:
        path = Path(override)
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        path = Path(base) / APP_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return data_dir() / "ipintel.sqlite3"


def settings_path() -> Path:
    return data_dir() / "settings.json"


def log_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path
