"""Локальный mock AbuseIPDB API v2 (aiohttp) для тестов — реальные запросы не расходуются."""

from __future__ import annotations

import asyncio
import random
import time
from collections import defaultdict

from aiohttp import web

VALID_KEY = "a" * 40 + "0123456789" * 4  # 80 символов, как у настоящих ключей


def full_data(ip: str) -> dict:
    return {
        "ipAddress": ip,
        "isPublic": True,
        "ipVersion": 6 if ":" in ip else 4,
        "isWhitelisted": False,
        "abuseConfidenceScore": 87,
        "countryCode": "DE",
        "countryName": "Germany",
        "usageType": "Data Center/Web Hosting/Transit",
        "isp": "Mock Hosting GmbH",
        "domain": "mock.example",
        "hostnames": ["h1.mock.example"],
        "isTor": False,
        "totalReports": 3,
        "numDistinctUsers": 2,
        "lastReportedAt": "2026-12-01T10:00:00+00:00",
        "reports": [
            {"reportedAt": "2026-12-01T10:00:00+00:00", "comment": "x", "categories": [18, 22], "reporterId": 1,
             "reporterCountryCode": "US", "reporterCountryName": "United States"},
            {"categories": [22]},
            {"categories": [14]},
        ],
    }


class MockAbuseIPDB:
    def __init__(self, *, daily_limit: int = 1000, latency: float = 0.0, send_rate_headers: bool = True,
                 jitter: float = 0.0):
        self.jitter = jitter  # случайная задержка ПОСЛЕ списания лимита: ответы приходят не по порядку
        self.daily_limit = daily_limit
        self.remaining = daily_limit
        self.latency = latency
        self.send_rate_headers = send_rate_headers
        self.reset_at = int(time.time()) + 3600
        self.requests: list[dict] = []
        self.in_flight = 0
        self.max_in_flight = 0
        self.behaviors: dict[str, list] = defaultdict(list)  # ip -> очередь поведения
        self.data_overrides: dict[str, dict] = {}
        self.paused = asyncio.Event()
        self.paused.set()

    def rate_headers(self) -> dict:
        if not self.send_rate_headers:
            return {}
        return {"X-RateLimit-Limit": str(self.daily_limit), "X-RateLimit-Remaining": str(max(0, self.remaining))}

    async def handle_check(self, request: web.Request) -> web.Response:
        ip = request.query.get("ipAddress", "")
        self.requests.append({"ip": ip, "query": dict(request.query), "raw_path": request.raw_path,
                              "headers": dict(request.headers)})
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.latency:
                await asyncio.sleep(self.latency)
            await self.paused.wait()
            if request.headers.get("Key") != VALID_KEY:
                return web.json_response({"errors": [{"detail": "Authentication failed. Your API key is either missing, incorrect, or revoked.", "status": 401}]}, status=401)
            behavior = self.behaviors[ip].pop(0) if self.behaviors.get(ip) else None
            if behavior == 422:
                return web.json_response({"errors": [{"detail": "The ip address must be a valid IPv4 or IPv6 address.", "status": 422, "source": {"parameter": "ipAddress"}}]}, status=422)
            if behavior == 500:
                return web.json_response({"errors": [{"detail": "Server Error", "status": 500}]}, status=500)
            if behavior == 403:
                return web.json_response({"errors": [{"detail": "Forbidden", "status": 403}]}, status=403)
            if behavior == "short429":
                return web.json_response({"errors": [{"detail": "Too many", "status": 429}]}, status=429,
                                         headers={"Retry-After": "0", "X-RateLimit-Remaining": "50"})
            if behavior == "html":
                return web.Response(text="<html>oops</html>", content_type="text/html")
            if self.remaining <= 0:
                return web.json_response(
                    {"errors": [{"detail": f"Daily rate limit of {self.daily_limit} requests exceeded for this endpoint. See headers for additional details.", "status": 429}]},
                    status=429,
                    headers={"Retry-After": "29241", "X-RateLimit-Limit": str(self.daily_limit),
                             "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(self.reset_at)},
                )
            self.remaining -= 1
            headers = self.rate_headers()
            if self.jitter:
                await asyncio.sleep(random.uniform(0, self.jitter))
            data = self.data_overrides.get(ip, full_data(ip))
            if "verbose" not in request.query:
                data = {k: v for k, v in data.items() if k not in ("reports", "countryName")}
            return web.json_response({"data": data}, headers=headers)
        finally:
            self.in_flight -= 1

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/api/v2/check", self.handle_check)
        return app
