"""Модель результата проверки одного IP-адреса."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any

ABUSEIPDB_CHECK_URL = "https://www.abuseipdb.com/check/{ip}"


class CheckStatus:
    PENDING = "pending"
    OK = "ok"
    CACHED = "cached"
    ERROR = "error"

    LABELS = {
        PENDING: "В очереди",
        OK: "Проверено",
        CACHED: "Из кэша",
        ERROR: "Ошибка",
    }

    @classmethod
    def label(cls, status: str) -> str:
        return cls.LABELS.get(status, status)

    @classmethod
    def is_checked(cls, status: str) -> bool:
        return status in (cls.OK, cls.CACHED)


@dataclass
class IPResult:
    ip: str
    status: str = CheckStatus.PENDING
    score: int | None = None
    country_code: str | None = None
    isp: str | None = None
    usage_type: str | None = None
    domain: str | None = None
    hostnames: list[str] = field(default_factory=list)
    total_reports: int | None = None
    distinct_users: int | None = None
    last_reported_at: str | None = None  # ISO-8601 UTC
    is_tor: bool | None = None
    is_whitelisted: bool | None = None
    categories: list[int] = field(default_factory=list)  # по убыванию частоты
    reports_returned: int | None = None  # None — verbose не запрашивался
    checked_at: str | None = None  # ISO-8601 UTC
    error: str | None = None
    demo: bool = False

    @property
    def abuseipdb_url(self) -> str:
        return ABUSEIPDB_CHECK_URL.format(ip=self.ip)

    @property
    def is_checked(self) -> bool:
        return CheckStatus.is_checked(self.status)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "IPResult":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})
