"""Оформленный Excel-отчёт: цвет Abuse Score, флаги, ссылки, автофильтр, лист статистики."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.drawing.image import Image as XLImage
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
from openpyxl.drawing.xdr import XDRPositiveSize2D
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.units import pixels_to_EMU
from openpyxl.worksheet.worksheet import Worksheet

from app.core.columns import COLUMN_INDEX, COLUMNS, NO_DATA, NOT_CHECKED, raw_value
from app.core.flags import flag_path
from app.core.models import IPResult
from app.core.risk import risk_level
from app.exporters.common import SCORE_DISCLAIMER, export_metadata, is_formula_like
from app.services.stats import compute_stats

HEADER_FILL = PatternFill("solid", fgColor="1F2937")
HEADER_FONT = Font(bold=True, color="FFFFFF")
THIN = Side(style="thin", color="D1D5DB")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
DATE_FORMAT = "DD.MM.YYYY HH:MM"
FLAG_W, FLAG_H = 24, 18
ROW_HEIGHT_PT = 18


def _fill(hex_color: str) -> PatternFill:
    return PatternFill("solid", fgColor=hex_color.lstrip("#").upper())


def _set_text(cell, value: str) -> None:
    """Строка всегда записывается как текст: формулы из внешних данных не исполняются."""
    value = ILLEGAL_CHARACTERS_RE.sub("", value)
    cell.value = value
    if is_formula_like(value) or cell.data_type == "f":
        cell.data_type = "s"


def _write_header(ws: Worksheet, titles: list[str]) -> None:
    for col, title in enumerate(titles, start=1):
        cell = ws.cell(row=1, column=col, value=title)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
    ws.row_dimensions[1].height = 36


def _add_flag(ws: Worksheet, row: int, col: int, path: Path) -> None:
    img = XLImage(str(path))
    img.width, img.height = FLAG_W, FLAG_H
    marker = AnchorMarker(col=col - 1, colOff=pixels_to_EMU(4), row=row - 1, rowOff=pixels_to_EMU(3))
    img.anchor = OneCellAnchor(_from=marker, ext=XDRPositiveSize2D(pixels_to_EMU(FLAG_W), pixels_to_EMU(FLAG_H)))
    ws.add_image(img)


def _results_sheet(ws: Worksheet, results: list[IPResult], lang: str, with_flags: bool) -> None:
    ws.title = "Результаты"
    _write_header(ws, [c.title for c in COLUMNS])
    flag_col = COLUMN_INDEX["flag"] + 1
    for row, r in enumerate(results, start=2):
        ws.row_dimensions[row].height = ROW_HEIGHT_PT
        for col_idx, column in enumerate(COLUMNS, start=1):
            cell = ws.cell(row=row, column=col_idx)
            cell.border = BORDER
            cell.alignment = Alignment(vertical="center")
            value = raw_value(column.key, r, lang)
            if value is None:
                _set_text(cell, NO_DATA if r.is_checked else NOT_CHECKED)
                cell.font = Font(color="9CA3AF")
            elif isinstance(value, datetime):
                cell.value = value
                cell.number_format = DATE_FORMAT
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                cell.value = value
                cell.number_format = "0"
            else:
                _set_text(cell, str(value))

            if column.key == "score":
                level = risk_level(r.score if r.is_checked else None)
                cell.fill = _fill(level.color)
                cell.font = Font(bold=True, color=level.text_color.lstrip("#").upper())
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif column.key == "url":
                cell.hyperlink = r.abuseipdb_url
                cell.font = Font(color="0563C1", underline="single")
            elif column.key == "flag":
                cell.alignment = Alignment(horizontal="right", vertical="center")
                path = flag_path(r.country_code) if (with_flags and r.is_checked) else None
                if path:
                    _add_flag(ws, row, flag_col, path)
            elif column.key in ("total_reports", "distinct_users", "is_tor", "is_whitelisted"):
                cell.alignment = Alignment(horizontal="center", vertical="center")

    for col_idx, column in enumerate(COLUMNS, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = column.excel_width
    ws.freeze_panes = "A2"
    last_row = max(1, len(results) + 1)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{last_row}"


def _stats_sheet(ws: Worksheet, results: list[IPResult], lang: str, max_age_days: int | None) -> None:
    stats = compute_stats(results, lang)
    meta = export_metadata(max_age_days)
    bold = Font(bold=True)
    row = 1
    ws.cell(row=row, column=1, value="Отчёт IP Intelligence").font = Font(bold=True, size=14)
    row += 2

    def pair(label: str, value) -> None:
        nonlocal row
        ws.cell(row=row, column=1, value=label).font = bold
        cell = ws.cell(row=row, column=2, value=value)
        if isinstance(value, datetime):
            cell.number_format = DATE_FORMAT
        row += 1

    from app.core.timeutil import to_local_naive

    pair("Дата формирования", to_local_naive(meta["exported_at"]))
    pair("Источник данных", meta["source"])
    if max_age_days is not None:
        pair("Период анализа жалоб, дней", max_age_days)
    pair("Всего адресов", stats.total)
    pair("Проверено (включая кэш)", stats.checked)
    pair("Из кэша", stats.cached)
    pair("В очереди", stats.pending)
    pair("Ошибок", stats.errors)
    pair("Адресов Tor", stats.tor)
    pair("В Whitelist", stats.whitelisted)
    row += 1

    def table(title: str, headers: tuple[str, str], items: list[tuple]) -> None:
        nonlocal row
        ws.cell(row=row, column=1, value=title).font = Font(bold=True, size=12)
        row += 1
        for col, header in enumerate(headers, start=1):
            cell = ws.cell(row=row, column=col, value=header)
            cell.fill, cell.font, cell.border = HEADER_FILL, HEADER_FONT, BORDER
        row += 1
        for item in items:
            label, count = item[0], item[1]
            fill = item[2] if len(item) > 2 else None
            label_cell = ws.cell(row=row, column=1)
            _set_text(label_cell, str(label))
            label_cell.border = BORDER
            count_cell = ws.cell(row=row, column=2, value=count)
            count_cell.number_format = "0"
            count_cell.border = BORDER
            if fill:
                label_cell.fill = _fill(fill[0])
                label_cell.font = Font(color=fill[1].lstrip("#").upper(), bold=True)
            row += 1
        row += 1

    table("Распределение по уровню риска", ("Уровень", "Адресов"),
          [(lvl.label, n, (lvl.color, lvl.text_color)) for lvl, n in stats.by_risk])
    table("Страны", ("Страна", "Адресов"), [(name, n) for _, name, n in stats.countries])
    table("Интернет-провайдеры", ("ISP", "Адресов"), stats.isps)
    table("Типы использования сети", ("Тип", "Адресов"), stats.usage_types)
    ws.cell(row=row, column=1, value=SCORE_DISCLAIMER).font = Font(italic=True, color="6B7280")
    ws.column_dimensions["A"].width = 48
    ws.column_dimensions["B"].width = 22


def export_xlsx(
    path: Path, results: list[IPResult], lang: str = "ru", max_age_days: int | None = None, with_flags: bool = True
) -> None:
    wb = Workbook()
    _results_sheet(wb.active, results, lang, with_flags)
    _stats_sheet(wb.create_sheet("Статистика"), results, lang, max_age_days)
    wb.properties.creator = "IP Intelligence"
    wb.properties.title = "Отчёт о репутации IP-адресов"
    wb.save(path)
