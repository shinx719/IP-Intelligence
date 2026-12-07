"""Демонстрационный клиент: генерирует детерминированные синтетические ответы без сети.

Используется для знакомства с интерфейсом без API-ключа. Результаты помечаются как демо,
не кэшируются и не выдаются за реальные данные AbuseIPDB.
"""

from __future__ import annotations

import asyncio
import hashlib
import random
from datetime import timedelta
from typing import Any

from app.api.ratelimit import RateLimitInfo
from app.core.timeutil import utc_now

_COUNTRIES = ["US", "DE", "NL", "RU", "CN", "KZ", "FR", "GB", "BR", "IN", "SG", "UA", "JP", "TR", "VN", "IR"]
_ISPS = [
    "Demo Hosting LLC",
    "Example Cloud Services",
    "Synthetic Telecom",
    "Test Broadband Inc.",
    "Sample Datacenter GmbH",
    "Mock Mobile Networks",
]
_USAGE = [
    "Data Center/Web Hosting/Transit",
    "Fixed Line ISP",
    "Mobile ISP",
    "Commercial",
    "University/College/School",
    "Content Delivery Network",
]


class DemoClient:
    def __init__(self, *, daily_limit: int = 1000, latency: tuple[float, float] = (0.05, 0.25)):
        self._limit = daily_limit
        self._remaining = daily_limit
        self._latency = latency

    async def __aenter__(self) -> "DemoClient":
        return self

    async def __aexit__(self, *exc) -> None:
        return None

    async def check(self, ip: str, max_age_days: int = 90, verbose: bool = True) -> tuple[dict[str, Any], RateLimitInfo]:
        seed = int.from_bytes(hashlib.sha256(ip.encode()).digest()[:8], "big")
        rnd = random.Random(seed)
        await asyncio.sleep(rnd.uniform(*self._latency))
        self._remaining = max(0, self._remaining - 1)
        reset = (utc_now() + timedelta(hours=8)).timestamp()
        rate = RateLimitInfo(limit=self._limit, remaining=self._remaining, reset_at=reset)

        bucket = rnd.random()
        if bucket < 0.35:
            score = 0
        elif bucket < 0.55:
            score = rnd.randint(1, 24)
        elif bucket < 0.7:
            score = rnd.randint(25, 49)
        elif bucket < 0.85:
            score = rnd.randint(50, 79)
        else:
            score = rnd.randint(80, 100)
        total = 0 if score == 0 else rnd.randint(1, 400)
        users = min(total, rnd.randint(1, 60)) if total else 0
        last = (utc_now() - timedelta(hours=rnd.randint(1, 24 * min(max_age_days, 90)))).isoformat() if total else None
        country = rnd.choice(_COUNTRIES)
        data: dict[str, Any] = {
            "ipAddress": ip,
            "isPublic": True,
            "ipVersion": 6 if ":" in ip else 4,
            "isWhitelisted": rnd.random() < 0.05,
            "abuseConfidenceScore": score,
            "countryCode": country,
            "usageType": rnd.choice(_USAGE),
            "isp": rnd.choice(_ISPS),
            "domain": f"demo-{rnd.randint(1, 40)}.example",
            "hostnames": [f"host-{rnd.randint(1, 999)}.demo.example"] if rnd.random() < 0.6 else [],
            "isTor": score > 60 and rnd.random() < 0.3,
            "totalReports": total,
            "numDistinctUsers": users,
            "lastReportedAt": last,
        }
        if verbose:
            reports = []
            for _ in range(min(total, 25)):
                reports.append({"categories": rnd.sample(range(1, 24), k=rnd.randint(1, 3))})
            data["reports"] = reports
        return data, rate
