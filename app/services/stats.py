"""Статистика по набору результатов (UI и лист «Статистика» в Excel)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from app.core.countries import country_name
from app.core.labels import usage_type_label
from app.core.models import CheckStatus, IPResult
from app.core.risk import RISK_LEVELS, UNKNOWN_LEVEL, RiskLevel, risk_level


@dataclass
class Stats:
    total: int = 0
    checked: int = 0
    cached: int = 0
    pending: int = 0
    errors: int = 0
    tor: int = 0
    whitelisted: int = 0
    by_risk: list[tuple[RiskLevel, int]] = field(default_factory=list)
    countries: list[tuple[str | None, str, int]] = field(default_factory=list)  # (код, название, кол-во)
    isps: list[tuple[str, int]] = field(default_factory=list)
    usage_types: list[tuple[str, int]] = field(default_factory=list)


def compute_stats(results: list[IPResult], lang: str = "ru", top: int | None = None) -> Stats:
    stats = Stats(total=len(results))
    risk_counter: Counter[str] = Counter()
    countries: Counter[str | None] = Counter()
    isps: Counter[str] = Counter()
    usage: Counter[str] = Counter()
    for r in results:
        if r.status == CheckStatus.PENDING:
            stats.pending += 1
        elif r.status == CheckStatus.ERROR:
            stats.errors += 1
        if r.status == CheckStatus.CACHED:
            stats.cached += 1
        if not r.is_checked:
            risk_counter[UNKNOWN_LEVEL.key] += 1
            continue
        stats.checked += 1
        risk_counter[risk_level(r.score).key] += 1
        stats.tor += 1 if r.is_tor else 0
        stats.whitelisted += 1 if r.is_whitelisted else 0
        countries[r.country_code] += 1
        isps[r.isp or "Нет данных"] += 1
        usage[usage_type_label(r.usage_type, lang) or "Нет данных"] += 1

    stats.by_risk = [(lvl, risk_counter.get(lvl.key, 0)) for lvl in (*RISK_LEVELS, UNKNOWN_LEVEL)]
    stats.countries = [
        (code, country_name(code, lang) or (code or "Нет данных"), n) for code, n in countries.most_common(top)
    ]
    stats.isps = isps.most_common(top)
    stats.usage_types = usage.most_common(top)
    return stats
