"""Скроллбары таблицы результатов: hitbox, толщина, перетаскивание, Shift+колесо, стабильность при обновлениях."""

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.ui_helpers import close_window, make_window, synthetic_results  # noqa: I001  (задаёт offscreen)

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QEnterEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractItemView, QApplication

from app.core.models import CheckStatus
from app.core.settings import Settings
from app.ui import scrollbar as sb

pytestmark = pytest.mark.ui
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=[20, 100, 1000])
def rows(request):
    return request.param


@pytest.fixture(params=["dark", "light"])
def theme(request):
    return request.param


def results_window(qtbot, n, theme="dark"):
    win = make_window(qtbot, Settings(demo_mode=True, theme=theme))
    win.apply_theme(theme)
    win.navigate(1)
    win.results_page.model.set_results(synthetic_results(n))
    win.results_page.refresh_now()
    QApplication.processEvents()
    return win


def bars(win):
    table = win.results_page.table
    return table.horizontalScrollBar(), table.verticalScrollBar()


def center(rect):
    return QPoint(round(rect.center().x()), round(rect.center().y()))


def test_geometry_modes_and_min_handle(qtbot, rows, theme):
    win = results_window(qtbot, rows, theme)
    table = win.results_page.table
    h, v = bars(win)
    assert isinstance(h, sb.HitScrollBar) and isinstance(v, sb.HitScrollBar)
    assert h.height() == 24  # логические пиксели hitbox
    if v.isVisibleTo(table):  # при 20 строках вертикальная полоса не нужна и скрыта
        assert v.width() == 20
    else:
        assert rows == 20
    assert table.horizontalScrollMode() == QAbstractItemView.ScrollMode.ScrollPerPixel
    assert table.verticalScrollMode() == QAbstractItemView.ScrollMode.ScrollPerPixel
    assert h.hasTracking() and v.hasTracking()
    assert h.maximum() > 0  # 17 колонок шире окна
    assert 6 <= h.visual_thickness <= 8 and 6 <= v.visual_thickness <= 8
    for bar in (h, v):
        if bar.maximum() > 0:
            assert bar.handle_span()[1] >= 48
    if rows == 1000:
        assert v.handle_span()[1] == 48  # длинная таблица — минимальная длина бегунка
    if rows == 20:
        assert v.maximum() == 0 or v.handle_span()[1] > 48
    close_window(win)


def test_hover_expands_without_geometry_change(qtbot, theme):
    win = results_window(qtbot, 100, theme)
    h, v = bars(win)
    for bar in (h, v):
        geometry = bar.geometry()
        QApplication.sendEvent(bar, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
        qtbot.waitUntil(lambda b=bar: b.visual_thickness == pytest.approx(11, abs=0.01), timeout=2000)
        assert 10 <= bar.visual_thickness <= 12
        assert bar.geometry() == geometry
        QApplication.sendEvent(bar, QEvent(QEvent.Type.Leave))
        qtbot.waitUntil(lambda b=bar: b.visual_thickness == pytest.approx(7, abs=0.01), timeout=2000)
        assert bar.geometry() == geometry
    close_window(win)


@pytest.mark.parametrize("cross", [1, 22])
def test_press_beside_visible_handle_starts_drag(qtbot, rows, cross):
    """Нажатие в hitbox рядом с видимым бегунком (вне его 7 px) начинает перетаскивание, а не листание."""
    win = results_window(qtbot, rows)
    h, _ = bars(win)
    visible = h.handle_rect()
    press = QPoint(round(visible.center().x()), cross)
    assert not visible.contains(QPointF(press))  # точка действительно вне видимого бегунка
    values = []
    h.valueChanged.connect(values.append)
    QTest.mousePress(h, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press)
    assert h.isSliderDown() and h.is_dragging
    assert values == []  # не было перелистывания страницы
    for dx in (20, 40, 60, 80):
        QTest.mouseMove(h, press + QPoint(dx, 0))
    assert len(values) >= 3 and values == sorted(values)  # непрерывная прокрутка (tracking)
    QTest.mouseRelease(h, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press + QPoint(80, 0))
    assert not h.isSliderDown()
    close_window(win)


def test_press_near_handle_end_and_vertical_side(qtbot):
    win = results_window(qtbot, 1000)
    h, v = bars(win)
    start, length = h.handle_span()
    QTest.mousePress(h, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(round(start + length + 4), 12))  # 4 px за концом бегунка — в допуске
    assert h.is_dragging
    QTest.mouseRelease(h, Qt.MouseButton.LeftButton)
    v_start, v_len = v.handle_span()
    QTest.mousePress(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(1, round(v_start + 10)))
    assert v.is_dragging
    QTest.mouseMove(v, QPoint(1, round(v_start + 210)))
    assert v.value() > 0
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton)
    close_window(win)


def test_track_click_pages_instead_of_drag(qtbot):
    win = results_window(qtbot, 1000)
    _, v = bars(win)
    start, length = v.handle_span()
    QTest.mousePress(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(10, v.height() - 20))
    assert not v.is_dragging
    assert v.value() == v.pageStep()
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton)
    close_window(win)


def test_drag_is_more_contrast(qtbot, theme):
    win = results_window(qtbot, 1000, theme)
    _, v = bars(win)
    point = center(v.handle_rect())
    normal = v.grab().toImage().pixelColor(point)
    QTest.mousePress(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    dragging = v.grab().toImage().pixelColor(center(v.handle_rect()))
    accent = QColor(v.palette().color(v.palette().ColorRole.Link))
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton)
    assert normal != dragging
    assert abs(dragging.red() - accent.red()) < 8 and abs(dragging.green() - accent.green()) < 8
    close_window(win)


def test_shift_wheel_scrolls_horizontally(qtbot):
    win = results_window(qtbot, 100)
    table = win.results_page.table
    h, v = bars(win)
    viewport = table.viewport()
    pos = QPointF(200, 200)
    event = QWheelEvent(pos, viewport.mapToGlobal(pos), QPoint(0, 0), QPoint(0, -120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.ShiftModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(viewport, event)
    assert h.value() == sb.SHIFT_WHEEL_PX and v.value() == 0
    close_window(win)


def test_updates_do_not_move_or_resize_during_drag(qtbot):
    win = results_window(qtbot, 1000)
    page = win.results_page
    _, v = bars(win)
    v.setValue(v.maximum() // 2)
    start, length = v.handle_span()
    QTest.mousePress(v, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(10, round(start + 5)))
    value_before = v.value()
    first_row_ip = page.proxy.index(0, 0).data()
    for r in synthetic_results(1000)[::7]:
        r.score = 100 - (r.score or 0)
        r.status = CheckStatus.OK
        page._on_result(r)
    page._refresh_view()
    page._rebuild_filter_options()
    QApplication.processEvents()
    assert v.value() == value_before
    assert v.handle_span()[1] == length
    assert page.proxy.index(0, 0).data() == first_row_ip  # пересортировка отложена до отпускания
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: page.proxy.index(0, 0).data() != first_row_ip, timeout=3000)
    close_window(win)


def test_updates_keep_scroll_position(qtbot):
    win = results_window(qtbot, 1000)
    page = win.results_page
    h, v = bars(win)
    v.setValue(v.maximum() // 3)
    h.setValue(h.maximum() // 2)
    positions = (h.value(), v.value())
    for r in synthetic_results(1000)[::5]:
        page._on_result(r)
    page.refresh_now()
    QApplication.processEvents()
    assert (h.value(), v.value()) == positions
    close_window(win)


@pytest.mark.parametrize("scale", ["1", "1.25", "1.5"])
def test_windows_scaling(scale, tmp_path):
    """100/125/150%: hitbox остаётся 20/24 логических px (масштабируется в физических), захват работает."""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=scale, IPINTEL_HOME=str(tmp_path))
    proc = subprocess.run([sys.executable, str(ROOT / "tests" / "scale_probe.py")], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    assert data["dpr"] == pytest.approx(float(scale))
    assert data["h_height"] == 24 and data["v_width"] == 20
    assert data["h_physical"] == round(24 * float(scale))
    assert data["drag_started"] and data["moved"] and data["min_handle"] >= 48
