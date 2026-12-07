"""Работа со временем: хранение в UTC ISO-8601, отображение в локальном времени."""

from __future__ import annotations

from datetime import datetime, timezone


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().replace(microsecond=0).isoformat()


def parse_iso(value: str | None) -> datetime | None:
    """Разбирает ISO-8601 (в т.ч. с 'Z'). Возвращает aware datetime или None."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def to_local_naive(value: str | None) -> datetime | None:
    """Для Excel: локальное время без tzinfo."""
    dt = parse_iso(value)
    if dt is None:
        return None
    return dt.astimezone().replace(tzinfo=None, microsecond=0)


def format_local(value: str | None) -> str | None:
    dt = to_local_naive(value)
    return dt.strftime("%d.%m.%Y %H:%M") if dt else None


def format_epoch_local(epoch: float | int | None) -> str | None:
    if epoch is None:
        return None
    try:
        return datetime.fromtimestamp(float(epoch)).strftime("%d.%m.%Y %H:%M")
    except (OverflowError, OSError, ValueError):
        return None
