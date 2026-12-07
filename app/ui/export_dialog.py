"""Экспорт результатов в фоне с выбором файла."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget

from app.core.models import IPResult
from app.exporters import FORMATS, export_results
from app.ui.tasks import run_in_background


def default_export_path(fmt: str, suffix: str = "") -> str:
    docs = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    return str(Path(docs) / f"ip-intelligence_{stamp}{suffix}{FORMATS[fmt][1]}")


def export_with_dialog(parent: QWidget, fmt: str, results: list[IPResult], *, lang: str, max_age_days: int | None,
                       on_status=None, suffix: str = "") -> None:
    if not results:
        QMessageBox.information(parent, "Экспорт", "Нет строк для экспорта.")
        return
    title, ext = FORMATS[fmt]
    path, _ = QFileDialog.getSaveFileName(parent, "Экспорт результатов", default_export_path(fmt, suffix), title)
    if not path:
        return
    if not path.lower().endswith(ext):
        path += ext
    if on_status:
        on_status(f"Экспорт {len(results)} строк в {Path(path).name}…")

    def job():
        export_results(fmt, path, results, lang=lang, max_age_days=max_age_days)
        return path

    def done(saved: str):
        if on_status:
            on_status(f"Экспортировано: {saved}")

    def failed(message: str):
        QMessageBox.critical(parent, "Ошибка экспорта", f"Не удалось сохранить файл:\n{message}")

    run_in_background(job, done, failed)
