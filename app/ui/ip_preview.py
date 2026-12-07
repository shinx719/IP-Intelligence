"""Подсветка найденных адресов в поле ввода и список извлечённых адресов с ручным исключением.

Подсвечивается только видимая часть текста (плюс небольшой запас): разбор нескольких экранов текста занимает
миллисекунды, поэтому вставка и прокрутка больших журналов не блокируют интерфейс. Статус адреса
(к проверке / исключён / вне фильтра) берётся из последнего фонового анализа. Цвета — токены темы,
а вид выделения (заливка, зачёркивание, волнистое подчёркивание) различает состояния не только цветом.
"""

from __future__ import annotations

import ipaddress

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit

from app.parsers.ip_extractor import EXCLUSION_REASONS, classify, iter_occurrences
from app.services.import_service import ImportSummary
from app.ui.theme import qcolor

MARGIN = 256  # символов за пределами видимой области (адрес на границе экрана подсвечивается целиком)
MAX_SELECTIONS = 4000

# состояние адреса в тексте
CHECK = "check"  # будет проверен
EXCLUDED = "excluded"  # исключён автоматически (частный, служебный…)
MANUAL = "manual"  # исключён пользователем
FILTERED = "filtered"  # не указан в выбранном поле Source/Destination
INVALID = "invalid"  # некорректный адрес
PENDING = "pending"  # текст ещё не проанализирован

LEGEND = ("Флажок — адрес участвует в проверке. В тексте: заливка — к проверке, зачёркнут — исключён, "
          "пунктир — частный или служебный, волнистая линия — некорректный.")


def _alpha(color: QColor, alpha: int) -> QColor:
    color = QColor(color)
    color.setAlpha(alpha)
    return color


class InputHighlighter(QObject):
    """Подсвечивает адреса в видимой части QPlainTextEdit (ExtraSelections, без QSyntaxHighlighter)."""

    def __init__(self, edit: QPlainTextEdit):
        super().__init__(edit)
        self.edit = edit
        self.status: dict[str, str] = {}
        self._formats: dict[str, QTextCharFormat] = {}
        self._timer = QTimer(self, singleShot=True, interval=15, timeout=self.refresh)
        self.restyle()
        edit.verticalScrollBar().valueChanged.connect(self.schedule)
        edit.horizontalScrollBar().valueChanged.connect(self.schedule)
        edit.textChanged.connect(self.schedule)
        edit.viewport().installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Resize:
            self.schedule()
        return False

    def schedule(self, *_args) -> None:
        self._timer.start()

    def set_status(self, status: dict[str, str]) -> None:
        self.status = status
        self.schedule()

    def restyle(self) -> None:
        """Форматы из токенов активной темы."""
        accent, muted, danger = qcolor("accent"), qcolor("muted"), qcolor("danger")
        check = QTextCharFormat()
        check.setBackground(_alpha(accent, 80))
        pending = QTextCharFormat()
        pending.setBackground(_alpha(accent, 40))
        excluded = QTextCharFormat()
        excluded.setForeground(muted)
        excluded.setUnderlineStyle(QTextCharFormat.UnderlineStyle.DotLine)
        excluded.setUnderlineColor(muted)
        struck = QTextCharFormat()
        struck.setForeground(muted)
        struck.setFontStrikeOut(True)
        invalid = QTextCharFormat()
        invalid.setForeground(danger)
        invalid.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
        invalid.setUnderlineColor(danger)
        self._formats = {CHECK: check, PENDING: pending, EXCLUDED: excluded, MANUAL: struck, FILTERED: struck,
                         INVALID: invalid}
        self.schedule()

    def visible_range(self) -> tuple[int, int]:
        viewport = self.edit.viewport()
        first = self.edit.cursorForPosition(QPoint(0, 0)).position()
        last = self.edit.cursorForPosition(QPoint(viewport.width(), viewport.height())).position()
        end = max(0, self.edit.document().characterCount() - 1)
        return max(0, first - MARGIN), min(end, last + MARGIN)

    def refresh(self) -> None:
        doc = self.edit.document()
        start, end = self.visible_range()
        cursor = QTextCursor(doc)
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        chunk = cursor.selectedText()  # разделители абзацев (U+2029) — по одному символу, позиции совпадают
        selections = []
        for occ in iter_occurrences(chunk.replace(" ", "\n")):
            kind = INVALID if occ.ip is None else self.status.get(occ.ip, PENDING)
            sel = QTextEdit.ExtraSelection()
            sel.cursor = QTextCursor(doc)
            sel.cursor.setPosition(start + occ.start)
            sel.cursor.setPosition(start + occ.end, QTextCursor.MoveMode.KeepAnchor)
            sel.format = self._formats[kind]
            selections.append(sel)
            if len(selections) >= MAX_SELECTIONS:
                break
        self.edit.setExtraSelections(selections)


class IpPreviewModel(QAbstractListModel):
    """Уникальные извлечённые адреса: флажок — участвует ли адрес в проверке."""

    toggled = Signal(str, bool)  # адрес, включён в проверку

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[list[str]] = []  # [адрес, состояние, направление, причина исключения]
        self._cached: set[str] = set()

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def ips(self) -> list[str]:
        return [row[0] for row in self._rows]

    def state_of(self, row: int) -> str:
        return self._rows[row][1]

    def set_summary(self, summary: ImportSummary | None, field_filter: str, manual: set[str]) -> dict[str, str]:
        """Перестраивает список; возвращает состояние каждого адреса (для подсветки)."""
        self.beginResetModel()
        rows: list[list[str]] = []
        self._cached = set(summary.cached) if summary is not None else set()
        if summary is not None:
            directions = summary.extraction.directions
            for ip in summary.extraction.unique:
                if not summary.passes(ip, field_filter):
                    state = FILTERED
                elif ip in manual:
                    state = MANUAL
                else:
                    state = CHECK
                rows.append([ip, state, _direction_label(directions.get(ip)), ""])
            for ip in summary.extraction.excluded_ips:
                reason = EXCLUSION_REASONS.get(classify(ipaddress.ip_address(ip)) or "non_global", "")
                rows.append([ip, EXCLUDED, _direction_label(directions.get(ip)), reason])
        self._rows = rows
        self.endResetModel()
        return {row[0]: row[1] for row in rows}

    def label(self, row: int) -> str:
        ip, state, direction, reason = self._rows[row]
        tag = {CHECK: "в кэше" if ip in self._cached else "запрос к API", MANUAL: "исключён вручную",
               FILTERED: "не в выбранном поле", EXCLUDED: reason}[state]
        tags = [t for t in (direction, tag) if t]
        return f"{ip}   · {' · '.join(tags)}" if tags else ip

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
        if self._rows[index.row()][1] in (CHECK, MANUAL):
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        ip, state = self._rows[index.row()][:2]
        if role == Qt.ItemDataRole.DisplayRole:
            return self.label(index.row())
        if role == Qt.ItemDataRole.ToolTipRole:
            return {CHECK: "Будет проверен. Снимите флажок, чтобы исключить адрес из проверки.",
                    MANUAL: "Исключён вручную. Установите флажок, чтобы вернуть адрес в проверку.",
                    FILTERED: "Адрес не указан в выбранном поле журнала (Source/Destination) — не проверяется.",
                    EXCLUDED: "Частный или служебный адрес — AbuseIPDB его не оценивает."}[state]
        if role == Qt.ItemDataRole.CheckStateRole and state in (CHECK, MANUAL):
            return Qt.CheckState.Checked if state == CHECK else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.ForegroundRole and state != CHECK:
            return qcolor("muted")
        if role == Qt.ItemDataRole.UserRole:
            return ip
        return None

    def setData(self, index: QModelIndex, value, role=Qt.ItemDataRole.EditRole) -> bool:  # noqa: N802
        if role != Qt.ItemDataRole.CheckStateRole or not index.isValid():
            return False
        row = self._rows[index.row()]
        if row[1] not in (CHECK, MANUAL):
            return False
        include = Qt.CheckState(value) == Qt.CheckState.Checked
        new_state = CHECK if include else MANUAL
        if new_state != row[1]:
            row[1] = new_state
            self.dataChanged.emit(index, index)  # без сброса модели: прокрутка и выделение списка сохраняются
            self.toggled.emit(row[0], include)
        return True


def _direction_label(directions) -> str:
    if not directions:
        return ""
    if len(directions) == 2:
        return "источник и назначение"
    return "источник" if "src" in directions else "назначение"
