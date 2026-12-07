"""Аудит компоновки: пересечение элементов, обрезание текста, выход за границы окна.

Используется GUI-тестами и отдельным процессом масштабирования (scale_probe_layout.py).
"""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractScrollArea,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QScrollBar,
    QTableView,
    QWidget,
)

LEAF_TYPES = (QLabel, QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox, QProgressBar, QPlainTextEdit,
              QAbstractItemView)
# внутренности составных виджетов не проверяются отдельно
OPAQUE_PARENTS = (QAbstractItemView, QComboBox, QAbstractSpinBox, QLineEdit, QPlainTextEdit)
SIZES = [(1920, 1080), (1600, 900), (1366, 768), (1280, 720), (1024, 768)]
PAGE_NAMES = ["Проверка IP", "Результаты", "Статистика", "История", "Настройки"]


def sections(win):
    """Открывает по очереди все разделы окна, включая вкладки «Настроек» («Основные», «Оформление»);
    отдаёт название открытого раздела."""
    for index, name in enumerate(PAGE_NAMES):
        win.navigate(index)
        tabs = win.settings_page.tabs if win.stack.currentWidget() is win.settings_page else None
        if tabs is None:
            QApplication.processEvents()
            yield name
            continue
        for tab in range(tabs.count()):
            tabs.setCurrentIndex(tab)
            QApplication.processEvents()
            yield f"{name} · {tabs.tabText(tab)}"
        tabs.setCurrentIndex(0)


def _inside_opaque(widget: QWidget, stop: QWidget) -> bool:
    parent = widget.parentWidget()
    while parent is not None and parent is not stop:
        if isinstance(parent, OPAQUE_PARENTS):
            return True
        parent = parent.parentWidget()
    return False


def _is_ancestor(a: QWidget, b: QWidget) -> bool:
    parent = b.parentWidget()
    while parent is not None:
        if parent is a:
            return True
        parent = parent.parentWidget()
    return False


def _rect_in(widget: QWidget, ref: QWidget) -> QRect:
    return QRect(widget.mapTo(ref, widget.rect().topLeft()), widget.size())


def _scroll_owner(widget: QWidget, stop: QWidget) -> QScrollArea | None:
    parent = widget.parentWidget()
    while parent is not None and parent is not stop:
        if isinstance(parent, QScrollArea) and not isinstance(parent, QAbstractItemView):
            return parent
        parent = parent.parentWidget()
    return None


def leaves(root: QWidget) -> list[QWidget]:
    found = []
    for w in root.findChildren(QWidget):
        if not isinstance(w, LEAF_TYPES) or isinstance(w, QScrollBar) or not w.isVisibleTo(root):
            continue
        if _inside_opaque(w, root):
            continue
        found.append(w)
    return found


def _name(w: QWidget) -> str:
    text = ""
    if isinstance(w, (QLabel, QAbstractButton)):
        text = w.text()
    elif isinstance(w, QLineEdit):
        text = w.placeholderText()
    return f"{type(w).__name__}({text[:40]!r})"


def audit(win: QWidget, root: QWidget | None = None) -> list[str]:
    """Возвращает список проблем компоновки в `root` (по умолчанию — всё окно)."""
    root = root or win
    QApplication.processEvents()
    problems: list[str] = []
    items = leaves(root)
    window_rect = win.rect()
    for w in items:
        r = _rect_in(w, win)
        name = _name(w)
        # 1) не выходит за границы окна / прокручиваемой области
        owner = _scroll_owner(w, win)
        if owner is not None:
            content = owner.widget()
            if not _rect_in(content, win).contains(r):
                problems.append(f"{name}: за границами прокручиваемой области")
            if owner.horizontalScrollBar().maximum() > 0:
                problems.append(f"{name}: страница требует горизонтальной прокрутки")
        elif not window_rect.contains(r):
            problems.append(f"{name}: за границами окна {r} / {window_rect}")
        # 2) не обрезается родителем
        parent = w.parentWidget()
        if parent is not None and not isinstance(parent, QAbstractScrollArea) and \
                not parent.rect().contains(w.geometry()):
            problems.append(f"{name}: выходит за пределы родителя {type(parent).__name__}")
        # 3) не меньше минимально необходимого размера (иначе текст обрезается)
        hint = w.minimumSizeHint()
        if isinstance(w, QLabel) and w.wordWrap() and w.text():
            need_h = w.heightForWidth(w.width())
            if need_h > w.height() + 1:
                problems.append(f"{name}: перенесённый текст обрезан по высоте ({w.height()} < {need_h})")
        elif isinstance(w, (QLabel, QAbstractButton)) and w.text():
            if w.width() + 1 < hint.width() or w.height() + 1 < hint.height():
                problems.append(f"{name}: текст обрезан ({w.width()}x{w.height()} < {hint.width()}x{hint.height()})")
        elif isinstance(w, (QComboBox, QLineEdit, QAbstractSpinBox, QProgressBar)):
            if w.width() + 1 < hint.width() or w.height() + 1 < hint.height():
                problems.append(f"{name}: меньше минимального размера ({w.size().toTuple()} < {hint.toTuple()})")
    # 4) заголовки таблиц без переноса текста не обрезаны
    for view in root.findChildren(QTableView):
        if not view.isVisibleTo(root):
            continue
        header = view.horizontalHeader()
        if header.defaultAlignment() & Qt.TextFlag.TextWordWrap or not header.isVisible():
            continue
        for i in range(header.count()):
            if not header.isSectionHidden(i) and header.sectionSize(i) + 1 < header.sectionSizeHint(i):
                title = view.model().headerData(i, Qt.Orientation.Horizontal)
                problems.append(f"заголовок {title!r} обрезан ({header.sectionSize(i)} < {header.sectionSizeHint(i)})")
    # 5) попарные пересечения
    rects = [(w, _rect_in(w, win)) for w in items]
    for i, (a, ra) in enumerate(rects):
        for b, rb in rects[i + 1:]:
            if _is_ancestor(a, b) or _is_ancestor(b, a):
                continue
            if ra.intersects(rb):
                inter = ra.intersected(rb)
                if inter.width() > 1 and inter.height() > 1:
                    problems.append(f"пересечение: {_name(a)} и {_name(b)}")
    return problems


def min_gap(widgets: list[QWidget], ref: QWidget) -> int:
    """Минимальный зазор между соседними (по строке или столбцу) элементами, px."""
    rects = [_rect_in(w, ref) for w in widgets if w.isVisibleTo(ref)]
    gap = 10 ** 6
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            same_row = a.top() < b.bottom() and b.top() < a.bottom()
            same_col = a.left() < b.right() and b.left() < a.right()
            if same_row:
                gap = min(gap, b.left() - a.right() - 1 if b.left() > a.left() else a.left() - b.right() - 1)
            elif same_col:
                gap = min(gap, b.top() - a.bottom() - 1 if b.top() > a.top() else a.top() - b.bottom() - 1)
    return gap
