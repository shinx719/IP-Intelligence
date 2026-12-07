"""Единое описание колонок таблицы результатов (UI и экспорт используют одно и то же).

Порядок колонок зафиксирован требованиями (REQUIREMENTS.md, раздел 5).
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.core.countries import country_name
from app.core.labels import category_name, usage_type_label
from app.core.models import CheckStatus, IPResult
from app.core.timeutil import format_local, to_local_naive

NO_DATA = "Нет данных"
NOT_CHECKED = "—"


@dataclass(frozen=True)
class Column:
    key: str
    title: str
    excel_width: int


COLUMNS: tuple[Column, ...] = (
    Column("ip", "IP-адрес", 20),
    Column("score", "Abuse Confidence Score (%)", 14),
    Column("flag", "Флаг", 9),
    Column("country", "Страна", 24),
    Column("isp", "Интернет-провайдер (ISP)", 32),
    Column("usage_type", "Тип использования сети", 26),
    Column("domain", "Домен", 24),
    Column("hostnames", "Hostname", 32),
    Column("total_reports", "Количество жалоб", 12),
    Column("distinct_users", "Уникальных заявителей", 13),
    Column("last_reported_at", "Дата последней жалобы", 18),
    Column("is_tor", "Tor", 9),
    Column("is_whitelisted", "Whitelist", 10),
    Column("categories", "Категории злоупотреблений", 44),
    Column("checked_at", "Дата проверки", 18),
    Column("status", "Статус проверки", 14),
    Column("url", "Ссылка на AbuseIPDB", 42),
)

COLUMN_KEYS = tuple(c.key for c in COLUMNS)
COLUMN_INDEX = {c.key: i for i, c in enumerate(COLUMNS)}


def _bool_text(value: bool | None) -> str:
    if value is None:
        return NO_DATA
    return "Да" if value else "Нет"


def categories_text(result: IPResult, lang: str = "ru") -> str:
    if result.reports_returned is None:
        return NO_DATA
    if not result.categories:
        return "Нет жалоб" if (result.total_reports or 0) == 0 else NO_DATA
    text = ", ".join(category_name(c, lang) for c in result.categories)
    total = result.total_reports
    if total is not None and result.reports_returned < total:
        text += f" (по {result.reports_returned} из {total} жалоб)"
    return text


def raw_value(key: str, r: IPResult, lang: str = "ru") -> Any:
    """Типизированное значение (int / datetime / str / None) — для XLSX и сортировки.

    None означает «нет значения»: отображается как «Нет данных» или «—».
    """
    if key == "ip":
        return r.ip
    if key == "status":
        return CheckStatus.label(r.status) + (" (демо)" if r.demo else "")
    if key == "url":
        return r.abuseipdb_url
    if key == "checked_at":
        return to_local_naive(r.checked_at)
    if not r.is_checked:
        return None
    match key:
        case "score":
            return r.score
        case "flag":
            return r.country_code
        case "country":
            return country_name(r.country_code, lang)
        case "isp":
            return r.isp
        case "usage_type":
            return usage_type_label(r.usage_type, lang)
        case "domain":
            return r.domain
        case "hostnames":
            return ", ".join(r.hostnames) if r.hostnames else None
        case "total_reports":
            return r.total_reports
        case "distinct_users":
            return r.distinct_users
        case "last_reported_at":
            return to_local_naive(r.last_reported_at)
        case "is_tor":
            return _bool_text(r.is_tor)
        case "is_whitelisted":
            return _bool_text(r.is_whitelisted)
        case "categories":
            return categories_text(r, lang)
    raise KeyError(key)


def display_value(key: str, r: IPResult, lang: str = "ru") -> str:
    """Текстовое представление ячейки."""
    if key == "checked_at":
        return format_local(r.checked_at) or NOT_CHECKED
    if key == "last_reported_at" and r.is_checked:
        if r.last_reported_at is None and r.total_reports == 0:
            return "Нет жалоб"
        return format_local(r.last_reported_at) or NO_DATA
    value = raw_value(key, r, lang)
    if value is None:
        if key == "status" or key == "url":
            return ""
        return NO_DATA if r.is_checked else NOT_CHECKED
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    return str(value)


def sort_key(key: str, r: IPResult, lang: str = "ru") -> tuple:
    """Ключ сортировки: пустые значения всегда после заполненных при сортировке по возрастанию."""
    if key == "ip":
        addr = ipaddress.ip_address(r.ip)
        return (0, addr.version, int(addr))
    if key in ("score", "total_reports", "distinct_users"):
        value = raw_value(key, r, lang)
        return (0, value) if value is not None else (1, 0)
    if key in ("checked_at", "last_reported_at"):
        value = raw_value(key, r, lang)
        return (0, value.timestamp()) if value is not None else (1, 0.0)
    text = display_value(key, r, lang)
    empty = text in (NO_DATA, NOT_CHECKED, "")
    return (1 if empty else 0, text.casefold())
