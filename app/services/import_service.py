"""Подготовка проверки: извлечение адресов и сводка (найдено / уникальных / исключено / в кэше)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.database.repository import Repository
from app.parsers.file_import import extract_from_files
from app.parsers.ip_extractor import EXCLUSION_REASONS, ExtractionResult, extract_ips


@dataclass
class ImportSummary:
    extraction: ExtractionResult
    cached: list[str] = field(default_factory=list)
    file_errors: list[str] = field(default_factory=list)

    @property
    def to_request(self) -> int:
        return len(self.extraction.unique) - len(self.cached)

    def describe(self) -> str:
        ex = self.extraction
        parts = [
            f"Найдено: {ex.total_found}",
            f"уникальных: {ex.unique_valid}",
            f"исключено: {ex.excluded_count}",
            f"некорректных: {ex.invalid_count}",
            f"в кэше: {len(self.cached)}",
            f"к запросу в API: {self.to_request}",
        ]
        return " · ".join(parts)

    def exclusion_details(self) -> str:
        ex = self.extraction
        if not ex.excluded:
            return ""
        return "; ".join(f"{EXCLUSION_REASONS.get(k, k)}: {v}" for k, v in ex.excluded.most_common())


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
