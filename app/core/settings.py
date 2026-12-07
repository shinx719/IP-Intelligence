"""Пользовательские настройки (JSON). API-ключ здесь НЕ хранится — только в keyring."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from app.core.themes import valid_theme_id

log = logging.getLogger(__name__)

MAX_CONCURRENCY = 5  # жёсткий верхний предел параллельных запросов к API


@dataclass
class Settings:
    max_age_days: int = 90
    cache_ttl_hours: int = 24
    concurrency: int = 5
    verbose: bool = True
    theme: str = "dark"  # id темы: dark (Original Dark), light, другие встроенные, system или user-…
    theme_overrides: dict = field(default_factory=dict)  # изменения встроенной темы (см. app/core/themes.py)
    country_language: str = "ru"
    demo_mode: bool = False
    auto_open_results: bool = True
    hidden_columns: list[str] = field(default_factory=list)

    def validated(self) -> "Settings":
        """Приводит значения к допустимым диапазонам."""
        self.max_age_days = _clamp(self.max_age_days, 1, 365, 90)
        self.cache_ttl_hours = _clamp(self.cache_ttl_hours, 1, 24 * 30, 24)
        self.concurrency = _clamp(self.concurrency, 1, MAX_CONCURRENCY, MAX_CONCURRENCY)
        self.verbose = bool(self.verbose)
        self.demo_mode = bool(self.demo_mode)
        self.auto_open_results = bool(self.auto_open_results)
        if not valid_theme_id(self.theme):
            self.theme = "dark"
        if not isinstance(self.theme_overrides, dict) or len(json.dumps(self.theme_overrides, default=str)) > 16384:
            self.theme_overrides = {}
        if self.country_language not in ("ru", "en"):
            self.country_language = "ru"
        if not isinstance(self.hidden_columns, list):
            self.hidden_columns = []
        self.hidden_columns = [str(c) for c in self.hidden_columns if isinstance(c, str)]
        return self

    @classmethod
    def load(cls, path: Path) -> "Settings":
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls().validated()
        except (OSError, ValueError) as exc:
            log.warning("Не удалось прочитать настройки (%s), используются значения по умолчанию", exc)
            return cls().validated()
        known = {f.name for f in fields(cls)}
        data = {k: v for k, v in raw.items() if k in known} if isinstance(raw, dict) else {}
        try:
            return cls(**data).validated()
        except TypeError:
            return cls().validated()

    def save(self, path: Path) -> None:
        self.validated()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)


def _clamp(value, lo: int, hi: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, number))
