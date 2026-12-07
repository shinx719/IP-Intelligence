"""Локализованные названия стран (Babel / CLDR)."""

from __future__ import annotations

from functools import lru_cache

from babel import Locale


@lru_cache(maxsize=4)
def _territories(lang: str) -> dict[str, str]:
    return dict(Locale.parse(lang).territories)


def country_name(code: str | None, lang: str = "ru") -> str | None:
    """Название страны по ISO 3166-1 alpha-2 коду или None, если код неизвестен."""
    if not code or len(code) != 2 or not code.isalpha():
        return None
    return _territories(lang if lang in ("ru", "en") else "ru").get(code.upper())
