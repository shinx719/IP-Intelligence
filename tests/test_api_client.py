import pytest

from app.api.client import AbuseIPDBClient, verify_key
from app.api.errors import (
    ApiResponseError,
    AuthError,
    InvalidRequestError,
    NetworkUnavailableError,
    QuotaExceededError,
    ServerError,
)
from app.api.ratelimit import RateLimitInfo
from tests.mock_api import VALID_KEY


def client(mock, key=VALID_KEY, **kw):
    kw.setdefault("backoff_base", 0.01)
    return AbuseIPDBClient(key, base_url=mock.base_url, **kw)


async def test_check_success_and_request_contract(mock_api):
    async with client(mock_api) as c:
        data, rate = await c.check("2606:4700:4700::1111", max_age_days=90, verbose=True)
    assert data["abuseConfidenceScore"] == 87
    assert rate.limit == 1000 and rate.remaining == 999
    req = mock_api.requests[0]
    assert req["ip"] == "2606:4700:4700::1111"
    assert req["headers"]["Key"] == VALID_KEY
    assert req["headers"]["Accept"] == "application/json"
    assert req["raw_path"] == "/api/v2/check?ipAddress=2606%3A4700%3A4700%3A%3A1111&maxAgeInDays=90&verbose"
    assert set(req["query"]) == {"ipAddress", "maxAgeInDays", "verbose"}  # ничего лишнего


async def test_non_verbose_has_no_flag(mock_api):
    async with client(mock_api) as c:
        data, _ = await c.check("8.8.8.8", verbose=False)
    assert "verbose" not in mock_api.requests[0]["query"]
    assert "reports" not in data


async def test_invalid_key_401(mock_api):
    async with client(mock_api, key="b" * 80) as c:
        with pytest.raises(AuthError) as exc:
            await c.check("8.8.8.8")
    assert exc.value.status == 401
    assert "b" * 80 not in str(exc.value)


async def test_403(mock_api):
    mock_api.behaviors["8.8.8.8"] = [403]
    async with client(mock_api) as c:
        with pytest.raises(AuthError):
            await c.check("8.8.8.8")


async def test_422(mock_api):
    mock_api.behaviors["8.8.8.8"] = [422]
    async with client(mock_api) as c:
        with pytest.raises(InvalidRequestError, match="422"):
            await c.check("8.8.8.8")


async def test_daily_limit_429(mock_api):
    mock_api.remaining = 0
    async with client(mock_api) as c:
        with pytest.raises(QuotaExceededError) as exc:
            await c.check("8.8.8.8")
    assert exc.value.rate.remaining == 0
    assert exc.value.rate.retry_after == 29241
    assert exc.value.rate.reset_at == mock_api.reset_at
    assert len(mock_api.requests) == 1  # дневной лимит не повторяется


async def test_short_429_is_retried(mock_api):
    mock_api.behaviors["8.8.8.8"] = ["short429"]
    async with client(mock_api) as c:
        data, _ = await c.check("8.8.8.8")
    assert data["ipAddress"] == "8.8.8.8"
    assert len(mock_api.requests) == 2


async def test_5xx_retried_then_success(mock_api):
    mock_api.behaviors["8.8.8.8"] = [500, 500]
    async with client(mock_api) as c:
        data, _ = await c.check("8.8.8.8")
    assert data["ipAddress"] == "8.8.8.8"
    assert len(mock_api.requests) == 3


async def test_5xx_limited_retries(mock_api):
    mock_api.behaviors["8.8.8.8"] = [500] * 10
    async with client(mock_api, max_retries=2) as c:
        with pytest.raises(ServerError):
            await c.check("8.8.8.8")
    assert len(mock_api.requests) == 3


async def test_non_json_response(mock_api):
    mock_api.behaviors["8.8.8.8"] = ["html"]
    async with client(mock_api) as c:
        with pytest.raises(ApiResponseError):
            await c.check("8.8.8.8")


async def test_network_unavailable():
    async with AbuseIPDBClient(VALID_KEY, base_url="http://127.0.0.1:9/api/v2", max_retries=2,
                               backoff_base=0.01, timeout=2) as c:
        with pytest.raises(NetworkUnavailableError):
            await c.check("8.8.8.8")


async def test_verify_key(mock_api):
    ok, message, rate = await verify_key(VALID_KEY, base_url=mock_api.base_url)
    assert ok and rate.limit == 1000
    ok, message, _ = await verify_key("c" * 80, base_url=mock_api.base_url)
    assert not ok and "401" in message


def test_https_default_and_repr_hides_key():
    c = AbuseIPDBClient(VALID_KEY)
    assert VALID_KEY not in repr(c)
    assert str(c._check_url("1.1.1.1", 90, True)).startswith("https://api.abuseipdb.com/api/v2/check?")


def test_rate_headers_parsing():
    info = RateLimitInfo.from_headers({"x-ratelimit-limit": "1000", "X-RateLimit-Remaining": "-5",
                                       "X-RateLimit-Reset": "1545973200", "Retry-After": "abc"})
    assert info.limit == 1000 and info.remaining is None and info.reset_at == 1545973200
    assert info.retry_after is None
