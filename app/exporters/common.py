"""Общие функции экспорта: защита от formula injection и метаданные."""

from __future__ import annotations

from app import __app_name__, __version__
from app.core.timeutil import utc_now_iso

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠")


def is_formula_like(value: str) -> bool:
    return bool(value) and value.lstrip(" ").startswith(FORMULA_PREFIXES)


def neutralize_formula(value: str) -> str:
    """CSV: значение, похожее на формулу, экранируется апострофом (рекомендация OWASP)."""
    return "'" + value if is_formula_like(value) else value


SCORE_DISCLAIMER = (
    "Abuse Confidence Score — оценка AbuseIPDB на основе жалоб пользователей, "
    "а не математическая вероятность вредоносности. Цветовая шкала условная."
)


def export_metadata(max_age_days: int | None = None) -> dict:
    meta = {"application": __app_name__, "version": __version__, "exported_at": utc_now_iso(), "source": "AbuseIPDB API v2"}
    if max_age_days is not None:
        meta["max_age_days"] = max_age_days
    return meta
