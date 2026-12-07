"""Ошибки API AbuseIPDB. Сообщения не содержат API-ключ."""

from __future__ import annotations

from app.api.ratelimit import RateLimitInfo


class ApiError(Exception):
    """Ошибка, относящаяся к одному запросу: IP помечается ошибкой, проверка продолжается."""

    def __init__(self, message: str, status: int | None = None, rate: RateLimitInfo | None = None):
        super().__init__(message)
        self.status = status
        self.rate = rate


class InvalidRequestError(ApiError):
    """HTTP 422 — некорректные параметры (например, адрес не принят API)."""


class ApiResponseError(ApiError):
    """Ответ не соответствует ожидаемому формату."""


class FatalApiError(ApiError):
    """Ошибка, после которой продолжать проверку бессмысленно: очередь сохраняется."""


class AuthError(FatalApiError):
    """HTTP 401/403 — неверный, отозванный или не имеющий прав ключ."""


class QuotaExceededError(FatalApiError):
    """HTTP 429 / исчерпан дневной лимит."""


class NetworkUnavailableError(FatalApiError):
    """Сеть недоступна или сервер не отвечает после ограниченного числа повторов."""


class TlsError(FatalApiError):
    """Ошибка проверки TLS-сертификата — запросы прекращаются."""


class ServerError(ApiError):
    """HTTP 5xx после исчерпания повторов."""
