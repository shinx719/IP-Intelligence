"""Самодиагностика сборки: `IP-Intelligence.exe --selftest <файл-отчёта>`.

Проверяет ресурсы и зависимости внутри EXE. API-ключ не используется; к AbuseIPDB
отправляется один запрос без ключа и без IP (ожидается отказ 401/422) — только для проверки TLS.
"""

from __future__ import annotations

import asyncio
import json
import ssl
import sys
import tempfile
import traceback
from pathlib import Path


def _check(name: str, fn, report: dict) -> None:
    try:
        report[name] = {"ok": True, "detail": fn()}
    except Exception as exc:  # отчёт должен собрать все проверки
        report[name] = {"ok": False, "detail": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()}


def run_selftest(out_path: str, network: bool = True) -> int:
    from app import __version__
    from app.core.countries import country_name
    from app.core.flags import flag_path
    from app.core.models import IPResult
    from app.core.normalize import normalize_check_data
    from app.exporters import export_results
    from app.parsers.ip_extractor import extract_ips

    report: dict = {"version": __version__, "frozen": bool(getattr(sys, "frozen", False))}
    _check("babel_ru", lambda: country_name("KZ") + " / " + country_name("US"), report)
    _check("babel_en", lambda: country_name("DE", "en"), report)

    def flags():
        path = flag_path("RU")
        if path is None:
            raise FileNotFoundError("assets/flags/ru.png")
        return str(path)

    _check("flags", flags, report)
    _check("parser", lambda: extract_ips("8.8.8.8:53 [2606:4700::1111]:443 10.0.0.1").unique, report)

    def keyring_backend():
        import keyring

        from app.services.secrets import _ensure_backend

        _ensure_backend()
        return type(keyring.get_keyring()).__module__ + "." + type(keyring.get_keyring()).__name__

    _check("keyring", keyring_backend, report)
    _check("ssl_ca", lambda: ssl.create_default_context().cert_store_stats(), report)

    def xlsx():
        r = normalize_check_data("8.8.8.8", {"abuseConfidenceScore": 90, "countryCode": "US", "totalReports": 0},
                                 verbose=True, checked_at="2026-01-01T00:00:00+00:00")
        path = Path(tempfile.gettempdir()) / "ipintel_selftest.xlsx"
        export_results("xlsx", path, [r, IPResult(ip="1.1.1.1")], max_age_days=90)
        size = path.stat().st_size
        path.unlink()
        return size

    _check("xlsx_export", xlsx, report)

    if network:
        async def tls_probe():
            import aiohttp

            ctx = ssl.create_default_context()
            async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ctx)) as session:
                async with session.get("https://api.abuseipdb.com/api/v2/check",
                                       headers={"Accept": "application/json"}) as resp:
                    return f"HTTP {resp.status} (TLS OK)"

        _check("tls_abuseipdb", lambda: asyncio.run(tls_probe()), report)

    report["all_ok"] = all(v["ok"] for v in report.values() if isinstance(v, dict))
    Path(out_path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if report["all_ok"] else 1
