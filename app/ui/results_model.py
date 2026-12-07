"""Модель таблицы результатов, прокси для фильтрации/сортировки и делегат Abuse Score."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRectF, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from app.core.columns import COLUMN_INDEX, COLUMNS, NO_DATA, NOT_CHECKED, display_value, sort_key
from app.core.countries import country_name
from app.core.flags import flag_path
from app.core.labels import category_name
from app.core.models import CheckStatus, IPResult
from app.core.risk import risk_level
from app.core.themes import RISK_TOKENS, readable_on
from app.exporters.common import SCORE_DISCLAIMER
from app.ui.theme import qcolor, token

RESULT_ROLE = Qt.ItemDataRole.UserRole + 1
SCORE_COL = COLUMN_INDEX["score"]
FLAG_COL = COLUMN_INDEX["flag"]


@lru_cache(maxsize=512)
def flag_icon(code: str | None) -> QIcon | None:
    path = flag_path(code)
    if path is None:
        return None
    pixmap = QPixmap(str(path))
    return QIcon(pixmap) if not pixmap.isNull() else None


class ResultsModel(QAbstractTableModel):
    def __init__(self, lang_getter, parent=None):
        super().__init__(parent)
        self._rows: list[IPResult] = []
        self._index: dict[str, int] = {}
        self._lang = lang_getter

    # ---- данные ----
    def set_results(self, results: list[IPResult]) -> None:
        self.beginResetModel()
        self._rows = list(results)
        self._index = {r.ip: i for i, r in enumerate(self._rows)}
        self.endResetModel()

    def upsert(self, result: IPResult) -> None:
        row = self._index.get(result.ip)
        if row is None:
            row = len(self._rows)
            self.beginInsertRows(QModelIndex(), row, row)
            self._rows.append(result)
            self._index[result.ip] = row
            self.endInsertRows()
        else:
            self._rows[row] = result
            self.dataChanged.emit(self.index(row, 0), self.index(row, len(COLUMNS) - 1))

    def results(self) -> list[IPResult]:
        return list(self._rows)

    def result_at(self, row: int) -> IPResult:
        return self._rows[row]

    def sort_key_at(self, row: int, column: int) -> tuple:
        return sort_key(COLUMNS[column].key, self._rows[row], self._lang())

    def refresh_all(self) -> None:
        if self._rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, len(COLUMNS) - 1))

    # ---- Qt API ----
    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal or not 0 <= section < len(COLUMNS):
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section].title
        if role == Qt.ItemDataRole.ToolTipRole:
            if section == SCORE_COL:
                return SCORE_DISCLAIMER
            return COLUMNS[section].title
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        r = self._rows[index.row()]
        key = COLUMNS[index.column()].key
        lang = self._lang()
        if role == Qt.ItemDataRole.DisplayRole:
            return display_value(key, r, lang)
        if role == RESULT_ROLE:
            return r
        if role == Qt.ItemDataRole.DecorationRole and key == "flag" and r.is_checked:
            return flag_icon(r.country_code)
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(key, r, lang)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if key in ("score", "total_reports", "distinct_users", "is_tor", "is_whitelisted", "flag"):
                return int(Qt.AlignmentFlag.AlignCenter)
            return int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        if role == Qt.ItemDataRole.ForegroundRole:
            if key == "status" and r.status == CheckStatus.ERROR:
                return qcolor("danger")
            if display_value(key, r, lang) in (NO_DATA, NOT_CHECKED):
                return qcolor("muted")
        return None

    @staticmethod
    def _tooltip(key: str, r: IPResult, lang: str) -> str | None:
        if key == "status" and r.error:
            return r.error
        if key == "flag" and r.country_code:
            return f"{r.country_code} — {country_name(r.country_code, lang) or NO_DATA}"
        if key == "usage_type" and r.usage_type:
            return r.usage_type
        if key == "categories" and r.categories:
            return "\n".join(f"#{c} {category_name(c, 'en')} — {category_name(c, 'ru')}" for c in r.categories)
        if key == "url":
            return "Двойной щелчок — открыть в браузере"
        if key == "score":
            return SCORE_DISCLAIMER
        return None


RISK_FILTERS: list[tuple[str, str]] = [
    ("all", "Все уровни риска"),
    ("ge25", "Подозрительные (≥ 25%)"),
    ("ge50", "≥ 50%"),
    ("ge80", "≥ 80%"),
    ("clean", "0%"),
    ("low", "1–24%"),
    ("medium", "25–49%"),
    ("high", "50–79%"),
    ("critical", "80–100%"),
    ("unknown", "Не проверено / ошибка"),
]


class ResultsProxy(QSortFilterProxyModel):
    def __init__(self, lang_getter, parent=None):
        super().__init__(parent)
        self._lang = lang_getter
        self.text = ""
        self.country: str | None = None  # код страны, "" — без страны, None — все
        self.isp: str | None = None
        self.usage: str | None = None
        self.risk = "all"

    def set_filters(self, *, text=None, country=..., isp=..., usage=..., risk=None) -> None:
        self.beginFilterChange()
        if text is not None:
            self.text = text.strip().casefold()
        if country is not ...:
            self.country = country
        if isp is not ...:
            self.isp = isp
        if usage is not ...:
            self.usage = usage
        if risk is not None:
            self.risk = risk
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model: ResultsModel = self.sourceModel()  # type: ignore[assignment]
        r = model.result_at(source_row)
        if not self._risk_ok(r):
            return False
        if self.country is not None and (r.country_code or "") != self.country:
            return False
        if self.isp is not None and (r.isp or "") != self.isp:
            return False
        if self.usage is not None and (r.usage_type or "") != self.usage:
            return False
        if self.text:
            lang = self._lang()
            haystack = " ".join(
                filter(None, [r.ip, r.isp, r.domain, r.usage_type, " ".join(r.hostnames),
                              country_name(r.country_code, lang), r.country_code, r.error])
            ).casefold()
            if self.text not in haystack:
                return False
        return True

    def _risk_ok(self, r: IPResult) -> bool:
        if self.risk == "all":
            return True
        checked = r.is_checked and r.score is not None
        if self.risk == "unknown":
            return not checked
        if not checked:
            return False
        if self.risk.startswith("ge"):
            return r.score >= int(self.risk[2:])
        return risk_level(r.score).key == self.risk

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        model: ResultsModel = self.sourceModel()  # type: ignore[assignment]
        return model.sort_key_at(left.row(), left.column()) < model.sort_key_at(right.row(), right.column())


class ScoreDelegate(QStyledItemDelegate):
    """Abuse Score в виде цветной «таблетки» по условной шкале риска."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        r: IPResult | None = index.data(RESULT_ROLE)
        if r is None:
            return super().paint(painter, option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget else None
        if style:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        level = risk_level(r.score if r.is_checked else None)
        text = str(r.score) if (r.is_checked and r.score is not None) else ("Ошибка" if r.status == "error" else "—")
        if level.short and r.is_checked:  # уровень подписан текстом, а не только цветом
            text = f"{text} · {level.short}"
        background = token(RISK_TOKENS[level.key])
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        rect = QRectF(option.rect).adjusted(6, 5, -6, -5)
        width = min(rect.width(), max(64.0, painter.fontMetrics().horizontalAdvance(text) + 18.0))
        pill = QRectF(rect.center().x() - width / 2, rect.top(), width, rect.height())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(background))
        painter.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
        painter.setPen(QColor(readable_on(background)))  # чёрный/белый — что контрастнее
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()
