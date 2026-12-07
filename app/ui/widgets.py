"""Общие виджеты: навигационная кнопка, карточка показателя, горизонтальная диаграмма."""

from __future__ import annotations

import shiboken6
from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme import icon_font


class NavButton(QPushButton):
    def __init__(self, glyph: str, text: str, parent=None):
        super().__init__(parent)
        self.setObjectName("NavButton")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(40)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(12)
        self.icon_label = QLabel(glyph)
        self.icon_label.setObjectName("NavIcon")
        self.icon_label.setFont(icon_font(12))
        self.icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.text_label = QLabel(text)
        self.text_label.setObjectName("NavText")
        self.text_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.icon_label)
        layout.addWidget(self.text_label, 1)
        self._layout = layout
        self.toggled.connect(self._restyle)
        self._restyle(False)

    def set_compact(self, compact: bool) -> None:
        """Свёрнутая панель: только значок по центру, название — во всплывающей подсказке."""
        self.text_label.setVisible(not compact)
        self.setToolTip(self.text_label.text() if compact else "")
        align = Qt.AlignmentFlag.AlignCenter if compact else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        self._layout.setAlignment(self.icon_label, align)
        self._layout.setContentsMargins(*((0, 0, 0, 0) if compact else (12, 0, 12, 0)))

    def restyle(self) -> None:
        self._restyle(self.isChecked())

    def _restyle(self, checked: bool) -> None:
        # цвет задаётся правилами QSS темы по свойству active (без отдельных стилей у каждого виджета)
        for label in (self.icon_label, self.text_label):
            label.setProperty("active", checked)
            label.style().unpolish(label)
            label.style().polish(label)


class StatCard(QFrame):
    def __init__(self, label: str, value: str = "0", accent: str | None = None, parent=None):
        """accent — имя design token цвета значения (например, "danger")."""
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMinimumWidth(150)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(2)
        self.value_label = QLabel(value)
        self.value_label.setObjectName("CardValue")
        self._accent = accent
        self.restyle()
        caption = QLabel(label)
        caption.setObjectName("CardLabel")
        layout.addWidget(self.value_label)
        layout.addWidget(caption)

    def restyle(self) -> None:
        """Цвет значения — правило QSS темы по свойству tone (см. style.qss)."""
        if self._accent:
            self.value_label.setProperty("tone", self._accent)
            self.value_label.style().unpolish(self.value_label)
            self.value_label.style().polish(self.value_label)

    def set_value(self, value) -> None:
        self.value_label.setText(str(value))


class BarList(QWidget):
    """Горизонтальные столбцы: подпись, полоса, число. Рисуется вручную (без QtCharts)."""

    ROW_H = 26

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list[tuple[str, int, QColor, QIcon | None]] = []
        self._empty_text = "Нет данных"
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

    def set_items(self, items: list[tuple[str, int, QColor | str, QIcon | None]]) -> None:
        self._items = [(label, count, QColor(color), icon) for label, count, color, icon in items]
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(400, max(1, len(self._items)) * self.ROW_H + 8)

    def minimumSizeHint(self) -> QSize:
        # подписи сокращаются многоточием, поэтому ширина может быть меньше предпочтительной
        return QSize(220, self.sizeHint().height())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        text_color = self.palette().color(self.foregroundRole())
        muted = self.palette().color(self.palette().ColorRole.PlaceholderText)
        track = self.palette().color(self.palette().ColorRole.AlternateBase)
        if not self._items:
            painter.setPen(muted)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._empty_text)
            return
        fm = QFontMetrics(self.font())
        label_w = min(int(self.width() * 0.42), max(fm.horizontalAdvance(i[0]) for i in self._items) + 30)
        count_w = fm.horizontalAdvance("00000") + 8
        maximum = max(1, max(i[1] for i in self._items))
        for row, (label, count, color, icon) in enumerate(self._items):
            y = 4 + row * self.ROW_H
            x = 0
            if icon is not None:
                icon.paint(painter, 0, y + 5, 20, 15)
                x = 26
            painter.setPen(text_color)
            elided = fm.elidedText(label, Qt.TextElideMode.ElideRight, label_w - x - 6)
            painter.drawText(QRectF(x, y, label_w - x, self.ROW_H), Qt.AlignmentFlag.AlignVCenter, elided)
            bar_x = label_w + 4
            bar_w = max(0, self.width() - bar_x - count_w - 8)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(track)
            painter.drawRoundedRect(QRectF(bar_x, y + 8, bar_w, self.ROW_H - 16), 4, 4)
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(bar_x, y + 8, bar_w * count / maximum, self.ROW_H - 16), 4, 4)
            painter.setPen(text_color)
            painter.drawText(QRectF(self.width() - count_w, y, count_w, self.ROW_H),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, str(count))


def page_header(title: str, subtitle: str | None = None) -> QWidget:
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(2)
    label = QLabel(title)
    label.setObjectName("PageTitle")
    layout.addWidget(label)
    if subtitle:
        sub = QLabel(subtitle)
        sub.setObjectName("Muted")
        sub.setWordWrap(True)
        layout.addWidget(sub)
    return box


def accent(button: QPushButton) -> QPushButton:
    button.setProperty("accent", True)
    return button


def danger(button: QPushButton) -> QPushButton:
    button.setProperty("danger", True)
    return button


class _StretchColumnFitter(QObject):
    """Колонка растягивается, пока все колонки помещаются; иначе — ширина по содержимому и горизонтальная
    прокрутка, чтобы заголовки и значения не обрезались в узком окне."""

    def __init__(self, table: QTableView, column: int):
        super().__init__(table)
        self.table, self.column = table, column
        table.viewport().installEventFilter(self)  # ширина области — после изменения размера таблицы
        model = table.model()
        for signal in (model.modelReset, model.rowsInserted, model.rowsRemoved, model.dataChanged):
            signal.connect(self.fit)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Resize:
            self.fit()
        return False

    def fit(self, *_args) -> None:
        if not shiboken6.isValid(self.table):  # сигналы модели при уничтожении таблицы
            return
        header = self.table.horizontalHeader()
        need = sum(max(header.sectionSizeHint(i), self.table.sizeHintForColumn(i))
                   for i in range(header.count()) if not header.isSectionHidden(i))
        mode = QHeaderView.ResizeMode.Stretch if need <= self.table.viewport().width()             else QHeaderView.ResizeMode.ResizeToContents
        if header.sectionResizeMode(self.column) != mode:
            header.setSectionResizeMode(self.column, mode)


def fit_stretch_column(table: QTableView, column: int) -> None:
    _StretchColumnFitter(table, column)
