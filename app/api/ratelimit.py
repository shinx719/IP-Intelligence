"""Разбор заголовков лимитов AbuseIPDB.

X-RateLimit-Limit — дневной лимит; X-RateLimit-Remaining — остаток;
X-RateLimit-Reset — epoch-время сброса; Retry-After — секунды ожидания.
"""

from __future__ import annotations

from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Mapping


@dataclass
class RateLimitInfo:
    limit: int | None = None
    remaining: int | None = None
    reset_at: float | None = None
    retry_after: float | None = None

    @property
    def has_data(self) -> bool:
        return self.limit is not None or self.remaining is not None

    @classmethod
    def from_headers(cls, headers: Mapping[str, str]) -> "RateLimitInfo":
        def get(name: str) -> str | None:
            for key, value in headers.items():
                if key.lower() == name.lower():
                    return value
            return None

        return cls(
            limit=_nonneg_int(get("X-RateLimit-Limit")),
            remaining=_nonneg_int(get("X-RateLimit-Remaining")),
            reset_at=_nonneg_float(get("X-RateLimit-Reset")),
            retry_after=_retry_after(get("Retry-After")),
        )


def _nonneg_int(value: str | None) -> int | None:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _nonneg_float(value: str | None) -> float | None:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    seconds = _nonneg_float(value)
    if seconds is not None:
        return seconds
    try:  # HTTP-date
        from datetime import datetime, timezone

        dt = parsedate_to_datetime(value)
        return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None
