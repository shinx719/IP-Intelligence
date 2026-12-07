"""Полоса прокрутки с увеличенной областью захвата для таблицы результатов.

* Геометрия виджета постоянна (hitbox): горизонтальная — 24 px, вертикальная — 20 px (логические пиксели).
* Видимый бегунок — толщина из темы (по умолчанию 7 px), при наведении/перетаскивании плавно утолщается
  на 4 px внутри того же виджета. Hitbox от визуальной толщины не зависит. Цвета — design tokens темы.
* Бегунок не короче 48 px. Захват работает по всей толщине hitbox и на ±6 px вдоль оси от краёв бегунка.
* Во время перетаскивания длина бегунка зафиксирована: обновление данных не «дёргает» его.
Геометрия и попадания рассчитываются здесь же, поэтому отрисовка и hit-test всегда совпадают.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QPainter, QWheelEvent
from PySide6.QtWidgets import QAbstractItemView, QAbstractSlider, QApplication, QScrollBar, QWidget

from app.ui.theme import animations_enabled, qcolor, scrollbar_thickness

H_HITBOX = 24
V_HITBOX = 20
MIN_HANDLE = 48
END_TOLERANCE = 6
MARGIN = 2
SHIFT_WHEEL_PX = 60  # пикселей горизонтальной прокрутки на один «щелчок» колеса


class HitScrollBar(QScrollBar):
    def __init__(self, orientation: Qt.Orientation, parent=None):
        super().__init__(orientation, parent)
        self.hitbox = H_HITBOX if orientation == Qt.Orientation.Horizontal else V_HITBOX
        self.setTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setStyleSheet("QScrollBar { background: transparent; border: none; margin: 0; }")
        self._thickness = scrollbar_thickness()[0]
        self._hovered = False
        self._drag_offset: float | None = None
        self._frozen_length: float | None = None
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._set_thickness)
        self._repeat = QTimer(self)
        self._repeat.timeout.connect(self._repeat_page)
        self._repeat_action = QAbstractSlider.SliderAction.SliderNoAction
        self._repeat_target = 0.0

    # ---------- размеры ----------
    def sizeHint(self) -> QSize:
        if self.orientation() == Qt.Orientation.Horizontal:
            return QSize(super().sizeHint().width(), self.hitbox)
        return QSize(self.hitbox, super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:
        if self.orientation() == Qt.Orientation.Horizontal:
            return QSize(MIN_HANDLE + 2 * MARGIN, self.hitbox)
        return QSize(self.hitbox, MIN_HANDLE + 2 * MARGIN)

    @property
    def visual_thickness(self) -> float:
        return self._thickness

    @property
    def is_dragging(self) -> bool:
        return self._drag_offset is not None

    # ---------- геометрия ----------
    def _along_length(self) -> float:
        return float(self.width() if self.orientation() == Qt.Orientation.Horizontal else self.height())

    def _along(self, pos: QPointF) -> float:
        return pos.x() if self.orientation() == Qt.Orientation.Horizontal else pos.y()

    def handle_span(self) -> tuple[float, float]:
        """(начало, длина) бегунка вдоль оси, в логических пикселях виджета."""
        track = max(1.0, self._along_length() - 2 * MARGIN)
        span = self.maximum() - self.minimum()
        if span <= 0:
            return float(MARGIN), track
        if self._frozen_length is not None:
            length = min(self._frozen_length, track)
        else:
            length = track * self.pageStep() / (span + self.pageStep()) if self.pageStep() > 0 else MIN_HANDLE
            length = min(track, max(float(MIN_HANDLE), length))
        ratio = (self.sliderPosition() - self.minimum()) / span
        return MARGIN + (track - length) * ratio, length

    def handle_rect(self, thickness: float | None = None) -> QRectF:
        t = self._thickness if thickness is None else thickness
        start, length = self.handle_span()
        if self.orientation() == Qt.Orientation.Horizontal:
            return QRectF(start, (self.height() - t) / 2, length, t)
        return QRectF((self.width() - t) / 2, start, t, length)

    def hit_rect(self) -> QRectF:
        """Фактическая область захвата бегунка: вся толщина виджета + допуск вдоль оси."""
        start, length = self.handle_span()
        if self.orientation() == Qt.Orientation.Horizontal:
            return QRectF(start - END_TOLERANCE, 0, length + 2 * END_TOLERANCE, self.height())
        return QRectF(0, start - END_TOLERANCE, self.width(), length + 2 * END_TOLERANCE)

    def _value_for_start(self, start: float, length: float) -> int:
        track = max(1.0, self._along_length() - 2 * MARGIN)
        free = track - length
        span = self.maximum() - self.minimum()
        if free <= 0 or span <= 0:
            return self.minimum()
        ratio = min(1.0, max(0.0, (start - MARGIN) / free))
        return self.minimum() + round(ratio * span)

    # ---------- анимация толщины ----------
    def _set_thickness(self, value) -> None:
        self._thickness = float(value)
        self.update()

    def _animate_to(self, target: float) -> None:
        if not animations_enabled():  # анимации отключены в теме — сразу конечная толщина
            self._anim.stop()
            self._set_thickness(target)
            return
        if abs(self._thickness - target) < 0.01 and self._anim.state() != QVariantAnimation.State.Running:
            return
        self._anim.stop()
        self._anim.setStartValue(self._thickness)
        self._anim.setEndValue(target)
        self._anim.start()

    def _update_expanded(self) -> None:
        thin, thick = scrollbar_thickness()
        self._animate_to(thick if (self._hovered or self.is_dragging) else thin)

    def restyle(self) -> None:
        """Тема изменилась: новая толщина и цвета, геометрия (hitbox) прежняя."""
        self._anim.stop()
        thin, thick = scrollbar_thickness()
        self._set_thickness(thick if (self._hovered or self.is_dragging) else thin)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._update_expanded()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._update_expanded()
        super().leaveEvent(event)

    # ---------- мышь ----------
    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self.maximum() <= self.minimum():
            event.ignore()
            return
        pos = event.position()
        along = self._along(pos)
        start, length = self.handle_span()
        if self.hit_rect().contains(pos):
            self._frozen_length = length
            self._drag_offset = min(length, max(0.0, along - start))
            self.setSliderDown(True)
            self._update_expanded()
        else:  # клик по дорожке — постраничная прокрутка к точке нажатия с автоповтором
            self._repeat_action = (QAbstractSlider.SliderAction.SliderPageStepAdd if along > start + length
                                   else QAbstractSlider.SliderAction.SliderPageStepSub)
            self._repeat_target = along
            self.triggerAction(self._repeat_action)
            self._repeat.start(300)
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and self._frozen_length is not None:
            start = self._along(event.position()) - self._drag_offset
            self.setSliderPosition(self._value_for_start(start, self._frozen_length))
            event.accept()
            return
        event.ignore()

    def mouseReleaseEvent(self, event) -> None:
        self._repeat.stop()
        if self._drag_offset is not None:
            self._drag_offset = None
            self._frozen_length = None
            self.setSliderDown(False)
            self._update_expanded()
            self.update()
        event.accept()

    def _repeat_page(self) -> None:
        start, length = self.handle_span()
        reached = (start + length >= self._repeat_target
                   if self._repeat_action == QAbstractSlider.SliderAction.SliderPageStepAdd
                   else start <= self._repeat_target)
        if reached or not (QApplication.mouseButtons() & Qt.MouseButton.LeftButton):
            self._repeat.stop()
            return
        self.triggerAction(self._repeat_action)
        self._repeat.setInterval(50)

    # ---------- отрисовка ----------
    def paintEvent(self, event) -> None:
        if self.maximum() <= self.minimum():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        expanded = self._thickness > scrollbar_thickness()[0] + 0.5
        if expanded:  # еле заметная дорожка при наведении
            track = qcolor("scrollbar_hover")
            track.setAlpha(35)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(track)
            full = self.rect().adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
            t = self._thickness
            if self.orientation() == Qt.Orientation.Horizontal:
                rect = QRectF(full.left(), (self.height() - t) / 2, full.width(), t)
            else:
                rect = QRectF((self.width() - t) / 2, full.top(), t, full.height())
            painter.drawRoundedRect(rect, t / 2, t / 2)
        if self.is_dragging:
            color = qcolor("scrollbar_active")
        else:
            color = qcolor("scrollbar_hover" if self._hovered else "scrollbar")
        rect = self.handle_rect()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        radius = min(rect.width(), rect.height()) / 2
        painter.drawRoundedRect(rect, radius, radius)


class _ShiftWheelFilter(QObject):
    """Shift + колесо мыши → горизонтальная прокрутка (по пикселям)."""

    def __init__(self, view: QAbstractItemView):
        super().__init__(view)
        self._view = view

    def eventFilter(self, obj, event) -> bool:
        if event.type() != QEvent.Type.Wheel or not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            return False
        wheel: QWheelEvent = event
        bar = self._view.horizontalScrollBar()
        pixel = wheel.pixelDelta()
        if not pixel.isNull():
            delta = pixel.y() or pixel.x()
        else:
            angle = wheel.angleDelta()
            delta = round((angle.y() or angle.x()) / 120 * SHIFT_WHEEL_PX)
        if delta:
            bar.setValue(bar.value() - delta)
        return True


def install_hit_scrollbars(view: QAbstractItemView) -> None:
    view.setHorizontalScrollBar(HitScrollBar(Qt.Orientation.Horizontal, view))
    view.setVerticalScrollBar(HitScrollBar(Qt.Orientation.Vertical, view))
    view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    view.viewport().installEventFilter(_ShiftWheelFilter(view))
    # угол между полосами при широком hitbox не должен рисоваться отдельной рамкой
    corner = QWidget(view)
    corner.setStyleSheet("background: transparent; border: none;")
    view.setCornerWidget(corner)
