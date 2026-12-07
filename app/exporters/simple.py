"""Экспорт в CSV (UTF-8 BOM), JSON и TXT."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from app.core.columns import COLUMNS, display_value
from app.core.countries import country_name
from app.core.labels import category_name
from app.core.models import IPResult
from app.exporters.common import SCORE_DISCLAIMER, export_metadata, neutralize_formula


def export_csv(path: Path, results: list[IPResult], lang: str = "ru", delimiter: str = ";") -> None:
    """CSV в UTF-8 с BOM; разделитель «;» — стандарт для Excel с русской локалью."""
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter=delimiter, quoting=csv.QUOTE_MINIMAL)
        writer.writerow([c.title for c in COLUMNS])
        for r in results:
            writer.writerow([neutralize_formula(display_value(c.key, r, lang)) for c in COLUMNS])


def result_to_json(r: IPResult, lang: str = "ru") -> dict:
    data = r.to_dict()
    data["country_name"] = country_name(r.country_code, lang)
    data["category_names"] = [category_name(c, lang) for c in r.categories]
    data["abuseipdb_url"] = r.abuseipdb_url
    return data


def export_json(path: Path, results: list[IPResult], lang: str = "ru", max_age_days: int | None = None) -> None:
    payload = {
        "meta": {**export_metadata(max_age_days), "count": len(results), "note": SCORE_DISCLAIMER},
        "results": [result_to_json(r, lang) for r in results],
    }
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def export_txt(path: Path, results: list[IPResult]) -> None:
    Path(path).write_text("\n".join(r.ip for r in results) + ("\n" if results else ""), encoding="utf-8")
