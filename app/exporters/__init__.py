"""Экспорт результатов: XLSX, CSV (UTF-8 BOM), JSON, TXT."""

from __future__ import annotations

from pathlib import Path

from app.core.models import IPResult
from app.exporters.simple import export_csv, export_json, export_txt
from app.exporters.xlsx import export_xlsx

FORMATS = {
    "xlsx": ("Excel-отчёт (*.xlsx)", ".xlsx"),
    "csv": ("CSV UTF-8 (*.csv)", ".csv"),
    "json": ("JSON (*.json)", ".json"),
    "txt": ("Список IP (*.txt)", ".txt"),
}


def export_results(fmt: str, path: Path | str, results: list[IPResult], *, lang: str = "ru",
                   max_age_days: int | None = None) -> None:
    path = Path(path)
    if fmt == "xlsx":
        export_xlsx(path, results, lang, max_age_days)
    elif fmt == "csv":
        export_csv(path, results, lang)
    elif fmt == "json":
        export_json(path, results, lang, max_age_days)
    elif fmt == "txt":
        export_txt(path, results)
    else:
        raise ValueError(f"Неизвестный формат экспорта: {fmt}")


__all__ = ["FORMATS", "export_results", "export_xlsx", "export_csv", "export_json", "export_txt"]
