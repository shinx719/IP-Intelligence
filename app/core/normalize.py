"""Преобразование ответа AbuseIPDB в IPResult.

Ответ API — недоверенный внешний ввод: проверяются типы, диапазоны и длины,
удаляются управляющие символы. Отсутствующие поля остаются None («Нет данных»).
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from app.core.models import CheckStatus, IPResult
from app.core.timeutil import parse_iso

MAX_TEXT = 256
MAX_HOSTNAMES = 20
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f​-‏‪-‮⁦-⁩]")


def clean_text(value: Any, limit: int = MAX_TEXT) -> str | None:
    if not isinstance(value, str):
        return None
    text = _CONTROL_RE.sub(" ", value).strip()
    if not text:
        return None
    return text[:limit]


def _int(value: Any, lo: int = 0, hi: int | None = None) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = int(value)
    if number < lo:
        return None
    if hi is not None and number > hi:
        number = hi
    return number


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _country(value: Any) -> str | None:
    if isinstance(value, str) and len(value) == 2 and value.isascii() and value.isalpha():
        return value.upper()
    return None


def _iso(value: Any) -> str | None:
    dt = parse_iso(value) if isinstance(value, str) else None
    return dt.isoformat() if dt else None


def _categories(reports: Any) -> tuple[list[int], int | None]:
    if not isinstance(reports, list):
        return [], None
    counter: Counter[int] = Counter()
    for report in reports:
        if not isinstance(report, dict):
            continue
        cats = report.get("categories")
        if not isinstance(cats, list):
            continue
        for cat in cats:
            if isinstance(cat, int) and not isinstance(cat, bool) and 0 < cat < 1000:
                counter[cat] += 1
    ordered = [cat for cat, _ in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))]
    return ordered, len(reports)


def normalize_check_data(ip: str, data: dict[str, Any], *, verbose: bool, checked_at: str) -> IPResult:
    hostnames_raw = data.get("hostnames")
    hostnames: list[str] = []
    if isinstance(hostnames_raw, list):
        for item in hostnames_raw[:MAX_HOSTNAMES]:
            text = clean_text(item)
            if text:
                hostnames.append(text)

    categories, reports_returned = _categories(data.get("reports")) if verbose else ([], None)
    if verbose and reports_returned is None:
        reports_returned = 0 if data.get("totalReports") == 0 else None

    return IPResult(
        ip=ip,
        status=CheckStatus.OK,
        score=_int(data.get("abuseConfidenceScore"), 0, 100),
        country_code=_country(data.get("countryCode")),
        isp=clean_text(data.get("isp")),
        usage_type=clean_text(data.get("usageType"), 64),
        domain=clean_text(data.get("domain")),
        hostnames=hostnames,
        total_reports=_int(data.get("totalReports")),
        distinct_users=_int(data.get("numDistinctUsers")),
        last_reported_at=_iso(data.get("lastReportedAt")),
        is_tor=_bool(data.get("isTor")),
        is_whitelisted=_bool(data.get("isWhitelisted")),
        categories=categories,
        reports_returned=reports_returned,
        checked_at=checked_at,
    )
