"""Асинхронный клиент AbuseIPDB API v2 (endpoint CHECK).

* Один IP за запрос: GET https://api.abuseipdb.com/api/v2/check
* Заголовки: Key, Accept: application/json. В API передаются только ipAddress,
  maxAgeInDays и флаг verbose.
* HTTPS с проверкой сертификатов (контекст ssl по умолчанию, проверка не отключается).
* Ограниченные повторы при сетевых ошибках, 5xx и кратковременных 429.
"""

from __future__ import annotations

import asyncio
import json
import logging
import ssl
from typing import Any
from urllib.parse import quote

import aiohttp
from yarl import URL

from app import __version__
from app.api.errors import (
    ApiError,
    ApiResponseError,
    AuthError,
    InvalidRequestError,
    NetworkUnavailableError,
    QuotaExceededError,
    ServerError,
    TlsError,
)
from app.api.ratelimit import RateLimitInfo
from app.core.normalize import clean_text

log = logging.getLogger(__name__)

BASE_URL = "https://api.abuseipdb.com/api/v2"
MAX_RESPONSE_BYTES = 5 * 1024 * 1024


class AbuseIPDBClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = BASE_URL,
        timeout: float = 25.0,
        max_retries: int = 3,
        backoff_base: float = 1.0,
        short_wait_limit: float = 60.0,
    ):
        if not api_key:
            raise ValueError("API-ключ не задан")
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = aiohttp.ClientTimeout(total=timeout, connect=min(10.0, timeout))
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._short_wait_limit = short_wait_limit
        self._session: aiohttp.ClientSession | None = None

    def __repr__(self) -> str:  # ключ никогда не попадает в repr
        return f"AbuseIPDBClient(base_url={self._base_url!r})"

    async def __aenter__(self) -> "AbuseIPDBClient":
        ssl_context = ssl.create_default_context()  # проверка сертификата и имени хоста
        self._session = aiohttp.ClientSession(
            timeout=self._timeout,
            connector=aiohttp.TCPConnector(ssl=ssl_context, limit=10),
            headers={"Accept": "application/json", "User-Agent": f"IP-Intelligence/{__version__}"},
            trust_env=True,
        )
        return self

    async def __aexit__(self, *exc) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    def _check_url(self, ip: str, max_age_days: int, verbose: bool) -> URL:
        query = f"ipAddress={quote(ip, safe='')}&maxAgeInDays={int(max_age_days)}"
        if verbose:
            query += "&verbose"  # флаг без значения, как в официальной документации
        return URL(f"{self._base_url}/check?{query}", encoded=True)

    async def check(self, ip: str, max_age_days: int = 90, verbose: bool = True) -> tuple[dict[str, Any], RateLimitInfo]:
        if self._session is None:
            raise RuntimeError("Клиент не открыт (используйте 'async with')")
        url = self._check_url(ip, max_age_days, verbose)
        last_error: ApiError | None = None

        for attempt in range(self._max_retries + 1):
            if attempt:
                await asyncio.sleep(self._backoff_base * (2 ** (attempt - 1)))
            try:
                async with self._session.get(url, headers={"Key": self._api_key}, allow_redirects=False) as resp:
                    rate = RateLimitInfo.from_headers(resp.headers)
                    body = await _read_json(resp)
                    status = resp.status
            except aiohttp.ClientConnectorCertificateError as exc:
                raise TlsError(f"Ошибка проверки TLS-сертификата: {type(exc).__name__}") from None
            except aiohttp.ClientSSLError as exc:
                raise TlsError(f"Ошибка TLS-соединения: {type(exc).__name__}") from None
            except (aiohttp.ClientConnectionError, aiohttp.ClientPayloadError, asyncio.TimeoutError) as exc:
                last_error = NetworkUnavailableError(f"Сетевая ошибка: {type(exc).__name__}")
                log.warning("Сетевая ошибка при проверке %s (попытка %d): %s", ip, attempt + 1, type(exc).__name__)
                continue

            if status == 200:
                data = body.get("data") if isinstance(body, dict) else None
                if not isinstance(data, dict):
                    raise ApiResponseError("Некорректный формат ответа API", status, rate)
                return data, rate

            detail = _error_detail(body) or f"HTTP {status}"
            if status in (401, 403):
                raise AuthError(f"Ключ API отклонён (HTTP {status}): {detail}", status, rate)
            if status == 422:
                raise InvalidRequestError(f"Запрос отклонён API (HTTP 422): {detail}", status, rate)
            if status == 429:
                wait = rate.retry_after
                daily_exhausted = rate.remaining == 0 or wait is None or wait > self._short_wait_limit
                if daily_exhausted or attempt >= self._max_retries:
                    raise QuotaExceededError(f"Лимит запросов исчерпан (HTTP 429): {detail}", status, rate)
                log.info("Кратковременное ограничение 429, ожидание %.0f с", wait)
                await asyncio.sleep(wait)
                continue
            if status >= 500:
                last_error = ServerError(f"Ошибка сервера AbuseIPDB (HTTP {status})", status, rate)
                log.warning("HTTP %d при проверке %s (попытка %d)", status, ip, attempt + 1)
                continue
            raise ApiError(f"Неожиданный ответ API (HTTP {status}): {detail}", status, rate)

        assert last_error is not None
        raise last_error


async def _read_json(resp: aiohttp.ClientResponse) -> Any:
    chunks: list[bytes] = []
    size = 0
    async for chunk in resp.content.iter_chunked(65536):
        size += len(chunk)
        if size > MAX_RESPONSE_BYTES:
            return None
        chunks.append(chunk)
    try:
        return json.loads(b"".join(chunks).decode("utf-8", errors="replace"))
    except ValueError:
        return None


def _error_detail(body: Any) -> str | None:
    if not isinstance(body, dict):
        return None
    errors = body.get("errors")
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        return clean_text(errors[0].get("detail"), 300)
    return None


async def verify_key(api_key: str, *, base_url: str = BASE_URL) -> tuple[bool, str, RateLimitInfo | None]:
    """Проверка ключа одним запросом (расходует 1 запрос дневного лимита)."""
    try:
        async with AbuseIPDBClient(api_key, base_url=base_url, max_retries=1) as client:
            _, rate = await client.check("1.1.1.1", max_age_days=1, verbose=False)
        return True, "Ключ действителен", rate
    except ApiError as exc:
        return False, str(exc), exc.rate
