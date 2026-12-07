"""Локальные PNG-флаги (flag-icons, MIT). Emoji-флаги не используются: Windows их не отображает."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from app.core.paths import assets_dir


@lru_cache(maxsize=512)
def flag_path(code: str | None) -> Path | None:
    if not code or len(code) != 2 or not code.isascii() or not code.isalpha():
        return None
    path = assets_dir() / "flags" / f"{code.lower()}.png"
    return path if path.is_file() else None
