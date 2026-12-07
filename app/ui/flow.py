"""Адаптивные компоновки: строка с переносом (FlowLayout) и обёртка страницы с вертикальной прокруткой.

FlowLayout ведёт себя как QHBoxLayout, пока все элементы помещаются в одну строку (лишняя ширина
распределяется по коэффициентам stretch), а при нехватке ширины переносит элементы на следующие строки.
Элемент с флагом `solo` при переносе занимает отдельную строку (например, поле поиска).
Режим `uniform` — сетка из ячеек равной ширины с выравниванием строк по высоте (карточки, панели):
число колонок подбирается по ширине и балансируется (6 карточек → 6, 3+3 или 2+2+2).
Компоновка детерминирована и не использует таймеров — при изменении размера нет «дёрганья».
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QLayout,
    QLayoutItem,
    QScrollArea,
    QSizePolicy,
    QSpacerItem,
    QWidget,
    QWidgetItem,
)

MIN_SPACING = 8


class FlowLayout(QLayout):
    def __init__(self, parent: QWidget | None = None, h_spacing: int = MIN_SPACING, v_spacing: int = MIN_SPACING,
                 uniform: bool = False, max_columns: int = 0):
        super().__init__(parent)
        self._uniform = uniform
        self._max_columns = max_columns
        self._h = max(MIN_SPACING, h_spacing)
        self._v = max(MIN_SPACING, v_spacing)
        self._items: list[QLayoutItem] = []
        self._stretch: list[int] = []
        self._solo: list[bool] = []
        self._cache: dict = {}  # размеры до следующего invalidate() (как кэш QBoxLayout)
        self.setContentsMargins(0, 0, 0, 0)

    # ---------- наполнение ----------
    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802 (Qt API)
        self._items.append(item)
        self._stretch.append(0)
        self._solo.append(False)
        self.invalidate()

    def addWidget(self, widget: QWidget, stretch: int = 0, solo: bool = False) -> None:  # noqa: N802
        self.addChildWidget(widget)
        self._items.append(QWidgetItem(widget))
        self._stretch.append(stretch)
        self._solo.append(solo)
        self.invalidate()

    def addStretch(self, stretch: int = 1) -> None:  # noqa: N802
        self._items.append(QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum))
        self._stretch.append(stretch)
        self._solo.append(False)
        self.invalidate()

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        if not 0 <= index < len(self._items):
            return None
        self._stretch.pop(index)
        self._solo.pop(index)
        item = self._items.pop(index)
        self.invalidate()
        return item

    def spacing(self) -> int:
        return self._h

    # ---------- размеры ----------
    def invalidate(self) -> None:
        self._cache.clear()
        super().invalidate()

    def _cached(self, key, compute):
        if key not in self._cache:
            self._cache[key] = compute()
        return self._cache[key]

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802
        return Qt.Orientation.Horizontal

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._cached(("hfw", width), lambda: self._layout(QRect(0, 0, width, 0), apply=False))

    def sizeHint(self) -> QSize:  # noqa: N802
        """Предпочтительный размер — все элементы в одну строку."""
        return QSize(self._cached("hint", self._size_hint))

    def _size_hint(self) -> QSize:
        entries = self._entries()
        m = self.contentsMargins()
        width = sum(max(b, item.sizeHint().width()) for item, b, _s, _o in entries)
        width += self._h * max(0, len(entries) - 1)
        height = max((self._item_height(item, b) for item, b, _s, _o in entries), default=0)
        return QSize(width + m.left() + m.right(), height + m.top() + m.bottom())

    def minimumSize(self) -> QSize:  # noqa: N802
        """Минимум — самый широкий элемент (остальные переносятся)."""
        return QSize(self._cached("min", self._minimum_size))

    def _minimum_size(self) -> QSize:
        entries = self._entries()
        m = self.contentsMargins()
        width = max((b for _i, b, _s, _o in entries), default=0)
        height = max((self._item_height(item, b) for item, b, _s, _o in entries), default=0)
        return QSize(width + m.left() + m.right(), height + m.top() + m.bottom())

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._layout(rect, apply=True)

    # ---------- раскладка ----------
    def _entries(self) -> list[tuple[QLayoutItem, int, int, bool]]:
        result = []
        for item, stretch, solo in zip(self._items, self._stretch, self._solo):
            if isinstance(item, QSpacerItem):
                result.append((item, 0, stretch, False))
            elif not item.isEmpty():  # скрытые виджеты не занимают места
                result.append((item, self._basis(item), stretch, solo))
        return result

    @staticmethod
    def _basis(item: QLayoutItem) -> int:
        """Ширина элемента в строке: не меньше minimumSizeHint, даже если явный минимум задан меньше
        (явный setMinimumWidth в Qt перекрывает подсказку — так текст кнопок и обрезался)."""
        widget = item.widget()
        hint = widget.minimumSizeHint().width() if widget is not None else 0
        return max(item.minimumSize().width(), hint)

    @staticmethod
    def _item_height(item: QLayoutItem, width: int) -> int:
        if isinstance(item, QSpacerItem):
            return 0
        if item.hasHeightForWidth():
            height = item.heightForWidth(width)
        else:
            height = item.sizeHint().height()
        return max(item.minimumSize().height(), min(height, item.maximumSize().height()))

    def _rows(self, entries, width: int) -> list[list[tuple[QLayoutItem, int, int, bool]]]:
        if self._uniform:
            return self._grid_rows(entries, width)
        total = sum(b for _i, b, _s, _o in entries) + self._h * max(0, len(entries) - 1)
        wrapping = total > width
        rows: list[list] = []
        row: list = []
        used = 0
        for entry in entries:
            _item, basis, _stretch, solo = entry
            if wrapping and solo:
                if row:
                    rows.append(row)
                rows.append([entry])
                row, used = [], 0
                continue
            need = basis if not row else used + self._h + basis
            if row and need > width:
                rows.append(row)
                row, used = [entry], basis
            else:
                row.append(entry)
                used = need
        if row:
            rows.append(row)
        if len(rows) > 1:  # растяжки на краях перенесённых строк не нужны
            rows = [kept for r in rows if (kept := [e for e in r if not isinstance(e[0], QSpacerItem)])]
        return rows

    def _grid_rows(self, entries, width: int) -> list[list]:
        if not entries:
            return []
        cell = max(b for _i, b, _s, _o in entries)
        fit = max(1, min(len(entries), (width + self._h) // (cell + self._h)))
        if self._max_columns:
            fit = min(fit, self._max_columns)
        rows_needed = -(-len(entries) // fit)
        cols = -(-len(entries) // rows_needed)  # баланс: без «одинокого» элемента в последней строке
        return [entries[i:i + cols] for i in range(0, len(entries), cols)]

    def _layout(self, rect: QRect, apply: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        width = max(0, area.width())
        y = area.y()
        rows = self._rows(self._entries(), width)
        cols = len(rows[0]) if rows else 0
        for index, row in enumerate(rows):
            if self._uniform:
                cell = (width - self._h * (cols - 1)) // cols
                widths = [cell] * len(row)
            else:
                widths = self._distribute(row, width)
            heights = [self._item_height(item, w) for (item, *_), w in zip(row, widths)]
            row_h = max(heights, default=0)
            if self._uniform:  # ячейки строки одной высоты, как в сетке
                heights = [min(row_h, item.maximumSize().height()) for (item, *_) in row]
            if apply:
                x = area.x()
                for (item, *_), w, h in zip(row, widths, heights):
                    if not isinstance(item, QSpacerItem):
                        item.setGeometry(QRect(QPoint(x, y + (row_h - h) // 2), QSize(w, h)))
                    x += w + self._h
            y += row_h + (self._v if index < len(rows) - 1 else 0)
        return y - rect.y() + m.bottom()

    def _distribute(self, row, width: int) -> list[int]:
        widths = [basis for _i, basis, _s, _o in row]
        free = width - sum(widths) - self._h * max(0, len(row) - 1)
        if free <= 0:
            return widths
        stretch_total = sum(s for _i, _b, s, _o in row)
        if stretch_total == 0:
            # без коэффициентов: элементы получают предпочтительную ширину, не больше доступной
            for i, (item, basis, _s, _o) in enumerate(row):
                grow = min(free, max(0, item.sizeHint().width() - basis))
                widths[i] += grow
                free -= grow
            return widths
        given = 0
        last = max(i for i, (_it, _b, s, _o) in enumerate(row) if s > 0)
        for i, (item, _basis, stretch, _o) in enumerate(row):
            if stretch <= 0:
                continue
            extra = free - given if i == last else free * stretch // stretch_total
            limit = item.maximumSize().width()
            widths[i] = min(widths[i] + extra, limit)
            given += extra
        return widths


class FlowRow(QWidget):
    """Контейнер-строка с FlowLayout (удобно вставлять в обычные компоновки)."""

    def __init__(self, h_spacing: int = MIN_SPACING, v_spacing: int = MIN_SPACING, uniform: bool = False,
                 max_columns: int = 0, parent: QWidget | None = None):
        super().__init__(parent)
        self.flow = FlowLayout(self, h_spacing, v_spacing, uniform, max_columns)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def add(self, widget: QWidget, stretch: int = 0, solo: bool = False) -> QWidget:
        self.flow.addWidget(widget, stretch, solo)
        return widget

    def add_stretch(self, stretch: int = 1) -> None:
        self.flow.addStretch(stretch)


def min_height_for_width(layout: QLayout, width: int) -> int:
    """Минимальная высота вертикальной компоновки при заданной ширине.

    Для строк с переносом (heightForWidth) — их фактическая высота, для остальных — минимальная.
    QScrollArea для таких страниц берёт *предпочтительную* высоту и прокручивает раньше, чем нужно.
    """
    m = layout.contentsMargins()
    inner = width - m.left() - m.right()
    heights = []
    for i in range(layout.count()):
        item = layout.itemAt(i)
        if item.isEmpty():
            continue
        if item.hasHeightForWidth():
            heights.append(max(item.minimumSize().height(), item.heightForWidth(inner)))
        else:
            heights.append(item.minimumSize().height())
    spacing = max(0, layout.spacing())
    return sum(heights) + spacing * max(0, len(heights) - 1) + m.top() + m.bottom()


class SplitRow(QWidget):
    """Два блока рядом при достаточной ширине и друг под другом в узком окне (с сохранением растяжения)."""

    def __init__(self, first: QWidget, second: QWidget, breakpoint: int, stretch: tuple[int, int] = (3, 2),
                 spacing: int = 14, parent: QWidget | None = None):
        super().__init__(parent)
        self.breakpoint = breakpoint
        self.box = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(max(MIN_SPACING, spacing))
        # минимум задаёт minimumSizeHint(), а не layout: иначе горизонтальный минимум мешал бы сузить окно
        self.box.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.box.addWidget(first, stretch[0])
        self.box.addWidget(second, stretch[1])
        self._fit(self.width())

    @property
    def side_by_side(self) -> bool:
        return self.box.direction() == QBoxLayout.Direction.LeftToRight

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        """Ширина — как у вертикальной раскладки (в узком окне блоки встают друг под друга)."""
        items = [self.box.itemAt(i) for i in range(self.box.count())]
        mins = [item.minimumSize() for item in items]
        width = max((m.width() for m in mins), default=0)
        if self.side_by_side:
            height = max((m.height() for m in mins), default=0)
        else:
            height = sum(m.height() for m in mins) + self.box.spacing() * max(0, len(mins) - 1)
        return QSize(width, height)

    def _fit(self, width: int) -> None:
        direction = (QBoxLayout.Direction.LeftToRight if width >= self.breakpoint
                     else QBoxLayout.Direction.TopToBottom)
        if direction != self.box.direction():
            self.box.setDirection(direction)

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._fit(event.size().width())
        super().resizeEvent(event)


class PageScroll(QScrollArea):
    """Страница во всю высоту окна; вертикальная прокрутка — только когда элементы не помещаются даже в минимуме.

    Ширина содержимого всегда равна ширине области (горизонтальной прокрутки нет — строки переносятся).
    """

    def __init__(self, page: QWidget, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("PageScroll")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(page)
        page.installEventFilter(self)
        self._fitting = False

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.widget() and event.type() == QEvent.Type.LayoutRequest:
            self._fit()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        page = self.widget()
        return QSize(page.minimumSizeHint().width(), 0) if page is not None else QSize()

    def _fit(self) -> None:
        page = self.widget()
        if page is None or self._fitting:
            return
        self._fitting = True
        try:
            for _ in range(2):  # появление полосы прокрутки уменьшает ширину — второй проход
                width = self.viewport().width()
                need = min_height_for_width(page.layout(), width) if page.layout() else 0
                height = max(self.viewport().height(), need)
                if page.size() != QSize(width, height):
                    page.resize(width, height)
                if self.viewport().width() == width:
                    break
        finally:
            self._fitting = False
