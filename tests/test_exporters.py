import csv
import json
import zipfile
from datetime import datetime

from openpyxl import load_workbook

from app.core.columns import COLUMNS
from app.core.models import CheckStatus, IPResult
from app.core.normalize import normalize_check_data
from app.exporters import export_results
from tests.mock_api import full_data


def sample_results():
    a = normalize_check_data("8.8.8.8", full_data("8.8.8.8"), verbose=True, checked_at="2026-12-07T10:00:00+00:00")
    evil = full_data("1.1.1.1") | {"isp": '=HYPERLINK("http://evil.example","click")', "domain": "+cmd|' /C calc'!A0",
                                   "hostnames": ["@SUM(1+1)", "-2+3"], "countryCode": "RU",
                                   "abuseConfidenceScore": 12}
    b = normalize_check_data("1.1.1.1", evil, verbose=True, checked_at="2026-12-07T10:00:00+00:00")
    c = normalize_check_data("2606:4700::1111", {}, verbose=True, checked_at="2026-12-07T10:00:00+00:00")
    d = IPResult(ip="9.9.9.9", status=CheckStatus.ERROR, error="HTTP 422", checked_at="2026-12-07T10:00:00+00:00")
    e = IPResult(ip="4.4.4.4")
    return [a, b, c, d, e]


def test_xlsx_report(tmp_path):
    path = tmp_path / "r.xlsx"
    export_results("xlsx", path, sample_results(), max_age_days=90)
    wb = load_workbook(path)
    assert wb.sheetnames == ["Результаты", "Статистика"]
    ws = wb["Результаты"]
    assert [c.value for c in ws[1]] == [c.title for c in COLUMNS]
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:Q6"
    assert ws.column_dimensions["E"].width == 32
    # числовой формат и цвет score
    score = ws["B2"]
    assert score.value == 87 and score.number_format == "0"
    assert score.fill.fgColor.rgb.endswith("EF4444")
    assert ws["B3"].fill.fgColor.rgb.endswith("86EFAC")
    assert ws["B6"].fill.fgColor.rgb.endswith("6B7280")  # не проверено — серый
    # даты
    assert isinstance(ws["O2"].value, datetime) and ws["O2"].number_format == "DD.MM.YYYY HH:MM"
    # ссылки
    assert ws["Q2"].hyperlink.target == "https://www.abuseipdb.com/check/8.8.8.8"
    # кириллица и «Нет данных»
    assert ws["D2"].value == "Германия"
    assert ws["E4"].value == "Нет данных"
    # флаги-картинки: 2 строки с известной страной
    assert len(ws._images) == 2
    stats = wb["Статистика"]
    labels = [row[0].value for row in stats.iter_rows()]
    assert "Распределение по уровню риска" in labels and "Адресов Tor" in labels


def test_xlsx_formula_injection_neutralized(tmp_path):
    path = tmp_path / "r.xlsx"
    export_results("xlsx", path, sample_results())
    with zipfile.ZipFile(path) as zf:
        sheet = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
        assert "<f>" not in sheet and "<f " not in sheet
    ws = load_workbook(path)["Результаты"]
    assert ws["E3"].data_type == "s" and ws["E3"].value.startswith("=HYPERLINK")


def test_csv_utf8_bom_and_injection(tmp_path):
    path = tmp_path / "r.csv"
    export_results("csv", path, sample_results())
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(raw.decode("utf-8-sig").splitlines(), delimiter=";"))
    assert rows[0] == [c.title for c in COLUMNS]
    assert rows[1][3] == "Германия"
    assert rows[2][4] == "'=HYPERLINK(\"http://evil.example\",\"click\")"
    assert rows[2][6].startswith("'+")
    assert rows[2][7].startswith("'@")
    assert all(not cell.startswith(("=", "+", "-", "@")) for row in rows for cell in row)


def test_json_and_txt(tmp_path):
    export_results("json", tmp_path / "r.json", sample_results(), max_age_days=90)
    data = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert data["meta"]["count"] == 5 and data["meta"]["max_age_days"] == 90
    assert data["results"][0]["country_name"] == "Германия"
    assert data["results"][0]["abuseipdb_url"].endswith("/8.8.8.8")
    export_results("txt", tmp_path / "r.txt", sample_results()[:2])
    assert (tmp_path / "r.txt").read_text(encoding="utf-8") == "8.8.8.8\n1.1.1.1\n"
