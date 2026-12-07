"""Подготовка проверки: извлечение адресов и сводка (найдено / уникальных / исключено / в кэше).

Анализ выполняется локально (текст и кэш SQLite) и не обращается к AbuseIPDB: лимит API расходуется только
после запуска проверки пользователем. Исходный текст никуда не сохраняется.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

from app.database.repository import Repository
from app.parsers.file_import import extract_from_files
from app.parsers.ip_extractor import EXCLUSION_REASONS, ExtractionResult, extract_ips


# фильтр по явно указанным полям журнала (Source / Destination); направление не угадывается
FIELD_FILTERS = {"all": "Все адреса", "src": "Только источники (Source)", "dst": "Только назначения (Destination)"}


@dataclass
class Selection:
    """Адреса к проверке с учётом фильтра полей и ручных исключений."""

    ips: list[str]  # к проверке, в порядке появления
    filtered: list[str]  # не прошли фильтр по полю Source/Destination
    user_excluded: list[str]  # исключены вручную
    cached: int  # из ips — уже есть в кэше

    @property
    def to_request(self) -> int:
        """Ожидаемый расход лимита API: по одному запросу на адрес, которого нет в кэше."""
        return len(self.ips) - self.cached


@dataclass
class ImportSummary:
    extraction: ExtractionResult
    cached: list[str] = field(default_factory=list)
    file_errors: list[str] = field(default_factory=list)

    @property
    def to_request(self) -> int:
        return self.select().to_request

    def passes(self, ip: str, field_filter: str = "all") -> bool:
        return field_filter == "all" or field_filter in self.extraction.directions.get(ip, ())

    def select(self, field_filter: str = "all", user_excluded: Collection[str] = ()) -> Selection:
        cached = set(self.cached)
        ips, filtered, manual = [], [], []
        for ip in self.extraction.unique:
            if not self.passes(ip, field_filter):
                filtered.append(ip)
            elif ip in user_excluded:
                manual.append(ip)
            else:
                ips.append(ip)
        return Selection(ips, filtered, manual, sum(1 for ip in ips if ip in cached))

    def describe(self, selection: Selection | None = None) -> str:
        ex = self.extraction
        sel = selection or self.select()
        excluded = ex.excluded_count + len(sel.filtered) + len(sel.user_excluded)
        parts = [
            f"Найдено: {ex.total_found}",
            f"уникальных: {ex.unique_valid}",
            f"исключено: {excluded}",
            f"некорректных: {ex.invalid_count}",
            f"в кэше: {sel.cached}",
            f"к запросу в API: {sel.to_request}",
        ]
        return " · ".join(parts)

    def exclusion_details(self, selection: Selection | None = None) -> str:
        ex = self.extraction
        parts = [f"{EXCLUSION_REASONS.get(k, k)}: {v}" for k, v in ex.excluded.most_common()]
        if selection is not None and selection.filtered:
            parts.append(f"не указаны в выбранном поле (Source/Destination): {len(selection.filtered)}")
        if selection is not None and selection.user_excluded:
            parts.append(f"исключены вручную: {len(selection.user_excluded)}")
        return "; ".join(parts)


def summarize_text(
    text: str, db_path: Path | str, *, max_age_days: int, verbose: bool, ttl_hours: int, use_cache: bool = True
) -> ImportSummary:
    extraction = extract_ips(text)
    return _with_cache(ImportSummary(extraction), db_path, max_age_days, verbose, ttl_hours, use_cache)


def summarize_files(
    paths: list[Path], db_path: Path | str, *, max_age_days: int, verbose: bool, ttl_hours: int, use_cache: bool = True
) -> ImportSummary:
    extraction, errors = extract_from_files(paths)
    summary = ImportSummary(extraction, file_errors=errors)
    return _with_cache(summary, db_path, max_age_days, verbose, ttl_hours, use_cache)


def _with_cache(summary: ImportSummary, db_path, max_age_days, verbose, ttl_hours, use_cache) -> ImportSummary:
    if use_cache and summary.extraction.unique:
        repo = Repository.open(db_path)
        try:
            summary.cached = repo.cached_ips(
                summary.extraction.unique, max_age_days=max_age_days, verbose=verbose, ttl_hours=ttl_hours
            )
        finally:
            repo.close()
    return summary
