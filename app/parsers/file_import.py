"""Чтение TXT / LOG / CSV / TSV / XLSX для последующего извлечения IP-адресов.

Содержимое файлов обрабатывается только локально и никуда не отправляется.
"""

from __future__ import annotations

from pathlib import Path

from app.parsers.ip_extractor import ExtractionResult, extract_ips, merge

TEXT_SUFFIXES = {".txt", ".log", ".csv", ".tsv", ".list", ".lst", ".json", ".xml", ".ndjson"}
XLSX_SUFFIXES = {".xlsx", ".xlsm"}
SUPPORTED_SUFFIXES = TEXT_SUFFIXES | XLSX_SUFFIXES
MAX_FILE_BYTES = 200 * 1024 * 1024
FILE_DIALOG_FILTER = (
    "Поддерживаемые файлы (*.txt *.log *.csv *.tsv *.xlsx *.xlsm *.json *.xml);;"
    "Текст и логи (*.txt *.log *.json *.xml);;CSV (*.csv *.tsv);;Excel (*.xlsx *.xlsm);;Все файлы (*.*)"
)


class ImportFileError(Exception):
    pass


def decode_bytes(data: bytes) -> str:
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16")
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def read_text_file(path: Path) -> str:
    return decode_bytes(path.read_bytes())


def read_xlsx(path: Path) -> str:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # повреждённый/зашифрованный файл
        raise ImportFileError(f"Не удалось открыть Excel-файл: {exc}") from exc
    lines: list[str] = []
    try:
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                cells = [str(v) for v in row if v is not None]
                if cells:
                    lines.append(" ".join(cells))
    finally:
        wb.close()
    return "\n".join(lines)


def load_file_text(path: Path) -> str:
    path = Path(path)
    if not path.is_file():
        raise ImportFileError(f"Файл не найден: {path.name}")
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise ImportFileError(f"Файл {path.name} слишком большой ({size // (1024 * 1024)} МБ, максимум 200 МБ)")
    if path.suffix.lower() in XLSX_SUFFIXES:
        return read_xlsx(path)
    return read_text_file(path)


def extract_from_files(paths: list[Path]) -> tuple[ExtractionResult, list[str]]:
    """Возвращает объединённый результат и список ошибок по отдельным файлам."""
    results: list[ExtractionResult] = []
    errors: list[str] = []
    for path in paths:
        try:
            results.append(extract_ips(load_file_text(Path(path))))
        except (ImportFileError, OSError) as exc:
            errors.append(f"{Path(path).name}: {exc}")
    return merge(results), errors
