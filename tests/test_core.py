from PIL import Image

from app.core.columns import COLUMNS, NO_DATA, display_value, raw_value, sort_key
from app.core.countries import country_name
from app.core.flags import flag_path
from app.core.models import CheckStatus, IPResult
from app.core.normalize import normalize_check_data
from app.core.risk import risk_level
from app.core.settings import Settings
from tests.mock_api import full_data

EXPECTED_TITLES = [
    "IP-адрес", "Abuse Confidence Score (%)", "Флаг", "Страна", "Интернет-провайдер (ISP)",
    "Тип использования сети", "Домен", "Hostname", "Количество жалоб", "Уникальных заявителей",
    "Дата последней жалобы", "Tor", "Whitelist", "Категории злоупотреблений", "Дата проверки",
    "Статус проверки", "Ссылка на AbuseIPDB",
]


def test_column_order_is_fixed():
    assert [c.title for c in COLUMNS] == EXPECTED_TITLES


def test_risk_scale_boundaries():
    assert [risk_level(s).key for s in (0, 1, 24, 25, 49, 50, 79, 80, 100)] == [
        "clean", "low", "low", "medium", "medium", "high", "high", "critical", "critical"]
    assert risk_level(None).key == "unknown"


def test_normalize_full_response():
    r = normalize_check_data("8.8.8.8", full_data("8.8.8.8"), verbose=True, checked_at="2026-12-07T00:00:00+00:00")
    assert r.score == 87 and r.country_code == "DE" and r.is_tor is False
    assert r.categories == [22, 14, 18] or r.categories == [22, 18, 14]
    assert r.categories[0] == 22  # самая частая категория первой
    assert r.reports_returned == 3
    assert display_value("country", r) == "Германия"
    assert display_value("usage_type", r) == "Дата-центр / хостинг / транзит"
    assert "SSH" in display_value("categories", r)
    assert display_value("url", r) == "https://www.abuseipdb.com/check/8.8.8.8"


def test_missing_fields_are_no_data():
    r = normalize_check_data("8.8.8.8", {}, verbose=True, checked_at="2026-12-07T00:00:00+00:00")
    assert r.status == CheckStatus.OK
    for key in ("score", "country", "isp", "usage_type", "domain", "hostnames", "total_reports",
                "distinct_users", "last_reported_at", "is_tor", "is_whitelisted", "categories"):
        assert display_value(key, r) == NO_DATA, key


def test_untrusted_values_sanitized():
    data = {
        "abuseConfidenceScore": 250, "countryCode": "<script>", "isp": "Evil\x00‮ISP" + "x" * 1000,
        "hostnames": ["ok.example", 5, None, "\x1b[31mred"], "isTor": "yes", "totalReports": -4,
        "numDistinctUsers": True, "lastReportedAt": "not a date", "reports": [{"categories": [18, "x", -1, True]}, "bad"],
    }
    r = normalize_check_data("1.1.1.1", data, verbose=True, checked_at="2026-12-07T00:00:00+00:00")
    assert r.score == 100
    assert r.country_code is None
    assert "\x00" not in r.isp and "‮" not in r.isp and len(r.isp) <= 256
    assert r.hostnames == ["ok.example", "[31mred"]
    assert r.is_tor is None and r.total_reports is None and r.distinct_users is None
    assert r.last_reported_at is None
    assert r.categories == [18]


def test_verbose_disabled_categories_no_data():
    r = normalize_check_data("1.1.1.1", full_data("1.1.1.1"), verbose=False, checked_at="2026-12-07T00:00:00+00:00")
    assert r.reports_returned is None
    assert display_value("categories", r) == NO_DATA


def test_reports_limit_noted():
    data = full_data("1.1.1.1") | {"totalReports": 15000}
    r = normalize_check_data("1.1.1.1", data, verbose=True, checked_at="2026-12-07T00:00:00+00:00")
    assert "по 3 из 15000 жалоб" in display_value("categories", r)


def test_pending_rows_and_sorting():
    pending = IPResult(ip="2.2.2.2")
    assert display_value("score", pending) == "—"
    assert raw_value("score", pending) is None
    ok = IPResult(ip="1.1.1.1", status=CheckStatus.OK, score=10)
    assert sort_key("score", ok) < sort_key("score", pending)
    assert sort_key("ip", IPResult(ip="9.9.9.9")) < sort_key("ip", IPResult(ip="10.0.0.1"))


def test_country_names_babel():
    assert country_name("US") == "Соединенные Штаты"
    assert country_name("KZ") == "Казахстан"
    assert country_name("DE", "en") == "Germany"
    assert country_name("??") is None and country_name(None) is None


def test_flags_present_and_valid():
    common = "US RU KZ DE CN GB FR UA BR IN JP NL SG TR IR VN KR CA AU IT ES PL SE KG UZ BY HK TW".split()
    for code in common:
        path = flag_path(code)
        assert path is not None, code
        with Image.open(path) as img:
            assert img.size == (64, 48)
    assert flag_path("ZZ") is None and flag_path("../x") is None
    assert len(list(path.parent.glob("*.png"))) >= 240


def test_settings_roundtrip_and_clamp(tmp_path):
    path = tmp_path / "s.json"
    path.write_text('{"max_age_days": 999, "concurrency": 50, "theme": "neon", "unknown": 1}', encoding="utf-8")
    s = Settings.load(path)
    assert s.max_age_days == 365 and s.concurrency == 5 and s.theme == "dark"
    s.demo_mode = True
    s.save(path)
    assert Settings.load(path).demo_mode is True
    path.write_text("{broken", encoding="utf-8")
    assert Settings.load(path).max_age_days == 90
