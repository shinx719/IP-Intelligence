"""Адаптивность интерфейса: перенос строк, свёрнутое меню, отсутствие пересечений/обрезания, сохранение состояния."""

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.ui_helpers import close_window, make_window, synthetic_results  # noqa: I001  (задаёт offscreen)

import pytest
from PySide6.QtCore import QEvent, QItemSelectionModel, QObject
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton, QToolButton

from app.core.paths import db_path
from app.core.settings import Settings
from app.database.repository import Repository, SessionStatus
from app.ui import main_window as mw
from tests.layout_audit import PAGE_NAMES, SIZES, audit, min_gap

pytestmark = pytest.mark.ui
ROOT = Path(__file__).resolve().parents[1]
MIN_SIZE = mw.MIN_WINDOW
ALL_SIZES = [*SIZES, MIN_SIZE]


def seed_sessions():
    """Незавершённая сессия (баннер на «Проверке IP») и записи в «Истории»."""
    repo = Repository.open(db_path())
    for n in range(3):
        sid = repo.create_session(f"Сессия {n}", [f"45.33.0.{i + 1}" for i in range(5)], max_age_days=90,
                                  verbose=True, demo=True)
        if n:
            repo.set_session_status(sid, SessionStatus.COMPLETED)
        else:
            repo.set_session_status(sid, SessionStatus.PAUSED)
    repo.close()


def populated(qtbot, size=(1920, 1080), theme="dark", rows=100):
    seed_sessions()
    win = make_window(qtbot, Settings(demo_mode=True, theme=theme), size=size)
    win.apply_theme(theme)
    win.results_page.model.set_results(synthetic_results(rows))
    win.results_page.refresh_now()
    win.stats_page.refresh()
    win.check_page.input.setPlainText("8.8.8.8\n1.1.1.1")
    QApplication.processEvents()
    return win


def resize(win, size):
    win.resize(*size)
    QApplication.processEvents()
    QApplication.processEvents()


@pytest.mark.parametrize("size", ALL_SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("theme", ["dark", "light"])
def test_no_overlap_clipping_or_overflow(qtbot, size, theme):
    win = populated(qtbot, size, theme)
    assert (win.width(), win.height()) == size
    assert win.check_page.banner.isVisible() or win.check_page.banner.isVisibleTo(win.check_page)
    for index, name in enumerate(PAGE_NAMES):
        win.navigate(index)
        problems = audit(win)
        assert problems == [], f"{name} {size}: {problems}"
    close_window(win)


def test_minimum_size_is_small_and_enforced(qtbot):
    win = populated(qtbot, (1280, 720))
    assert (win.minimumWidth(), win.minimumHeight()) == MIN_SIZE
    assert MIN_SIZE[0] <= 683 and MIN_SIZE[1] <= 512  # помещается в 1024×768 при масштабе 150 %
    resize(win, (400, 300))
    assert (win.width(), win.height()) == MIN_SIZE
    for index in range(5):
        win.navigate(index)
        assert audit(win) == []
    close_window(win)


def _rows(widgets, ref):
    tops = sorted({w.mapTo(ref, w.rect().topLeft()).y() for w in widgets if w.isVisibleTo(ref)})
    return tops


def test_results_toolbar_single_row_wide_and_wraps_narrow(qtbot):
    win = populated(qtbot, (1920, 1080))
    win.navigate(1)
    page = win.results_page
    filters = [page.search, page.risk_combo, page.country_combo, page.isp_combo, page.usage_combo,
               page.btn_suspicious, page.btn_reset]
    assert len(_rows(filters, page)) == 1  # широкое окно — прежняя раскладка в одну строку
    assert page.search.width() > page.risk_combo.width()  # поиск по-прежнему шире фильтров
    for size in [(1024, 768), MIN_SIZE]:
        resize(win, size)
        search_y = page.search.mapTo(page, page.search.rect().topLeft()).y()
        others = [w for w in filters[1:] if w.mapTo(page, w.rect().topLeft()).y() == search_y]
        assert others == []  # поиск — на отдельной строке
        assert len(_rows(filters[1:], page)) >= 2  # фильтры — в несколько рядов
        assert page.search.width() >= page.width() - 2 * 28 - 2
    close_window(win)


@pytest.mark.parametrize("size", [(1920, 1080), (1366, 768), (1024, 768), MIN_SIZE], ids=str)
def test_spacing_at_least_8px(qtbot, size):
    win = populated(qtbot, size)
    groups = [
        (1, [win.results_page.search, win.results_page.risk_combo, win.results_page.country_combo,
             win.results_page.isp_combo, win.results_page.usage_combo, win.results_page.btn_suspicious,
             win.results_page.btn_reset]),
        (1, [win.results_page.btn_copy, win.results_page.btn_columns, win.results_page.btn_export]),
        (0, [win.check_page.btn_paste, win.check_page.btn_import, win.check_page.btn_clear,
             win.check_page.btn_analyze]),
        (0, [win.check_page.btn_start, win.check_page.btn_pause, win.check_page.btn_resume,
             win.check_page.btn_stop, win.check_page.progress, win.check_page.counter]),
        (3, [win.history_page.btn_open, win.history_page.btn_continue, win.history_page.btn_recheck,
             win.history_page.btn_export, win.history_page.btn_delete]),
        (4, [win.settings_page.btn_save_key, win.settings_page.btn_test_key, win.settings_page.btn_delete_key]),
    ]
    for page, widgets in groups:
        win.navigate(page)
        QApplication.processEvents()
        assert min_gap(widgets, win) >= 8, [w.text() if hasattr(w, "text") else w for w in widgets]
    close_window(win)


def test_sidebar_collapses_to_icons_with_tooltips(qtbot):
    win = populated(qtbot, (1280, 720))
    assert not win.sidebar_compact and win.sidebar.width() == mw.SIDEBAR_WIDTH
    assert all(b.text_label.isVisible() and not b.toolTip() for b in win.nav_buttons)
    resize(win, (1024, 768))
    assert win.sidebar_compact and win.sidebar.width() == mw.SIDEBAR_COMPACT_WIDTH
    assert [b.toolTip() for b in win.nav_buttons] == PAGE_NAMES
    assert not any(b.text_label.isVisible() for b in win.nav_buttons)
    assert win.limit_compact.isVisible() and not win.limit_box.isVisible()
    assert "Остаток лимита API" in win.limit_compact.toolTip()
    win.nav_buttons[2].click()  # навигация в свёрнутом режиме работает
    assert win.stack.currentIndex() == 2
    resize(win, (1366, 768))
    assert not win.sidebar_compact and win.limit_box.isVisible() and not win.limit_compact.isVisible()
    assert win.nav_buttons[2].isChecked()
    close_window(win)


def test_compact_limit_text():
    assert mw._short_count(980) == "980"
    assert mw._short_count(49990) == "50k"
    assert mw._short_count(12345) == "12.3k"
    assert mw._short_count(1_500_000) == "1.5M"
    assert mw._short_count(None) == "?"


def test_filters_selection_and_scroll_preserved_on_resize(qtbot):
    win = populated(qtbot, (1920, 1080), rows=1000)
    win.navigate(1)
    page = win.results_page
    page.search.setText("ISP 1")
    page.risk_combo.setCurrentIndex(page.risk_combo.findData("ge25"))
    page.country_combo.setCurrentIndex(2)
    page.refresh_now()
    QApplication.processEvents()
    table = page.table
    selection = table.selectionModel()
    for row in (2, 3, 5):
        selection.select(page.proxy.index(row, 0), QItemSelectionModel.SelectionFlag.Select |
                         QItemSelectionModel.SelectionFlag.Rows)
    selected = sorted(i.data() for i in selection.selectedRows())
    v, h = table.verticalScrollBar(), table.horizontalScrollBar()
    v.setValue(v.maximum() // 2)
    h.setValue(300)
    state = (page.search.text(), page.risk_combo.currentData(), page.country_combo.currentIndex(),
             page.isp_combo.currentIndex(), page.usage_combo.currentIndex())
    positions = (v.value(), h.value())
    rows_visible = page.proxy.rowCount()
    for size in [*SIZES, MIN_SIZE, (1920, 1080)]:
        resize(win, size)
        assert (page.search.text(), page.risk_combo.currentData(), page.country_combo.currentIndex(),
                page.isp_combo.currentIndex(), page.usage_combo.currentIndex()) == state
        assert sorted(i.data() for i in selection.selectedRows()) == selected
        assert page.proxy.rowCount() == rows_visible
        assert v.value() == min(positions[0], v.maximum())
        assert h.value() == min(positions[1], h.maximum())
    assert (v.value(), h.value()) == positions
    close_window(win)


class _VisibilityRecorder(QObject):
    def __init__(self, widgets):
        super().__init__()
        self.events = []
        for w in widgets:
            w.installEventFilter(self)

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() in (QEvent.Type.Show, QEvent.Type.Hide):
            self.events.append((obj, event.type()))
        return False


def test_resize_sweep_is_stable_without_flicker(qtbot):
    win = populated(qtbot, (1920, 1080))
    win.navigate(1)
    page = win.results_page
    controls = [w for cls in (QComboBox, QPushButton, QToolButton) for w in page.findChildren(cls) if w.isVisible()]
    controls += [page.search, page.table]
    recorder = _VisibilityRecorder(controls)
    modes = []
    geometry_wide = {id(w): w.geometry() for w in controls}
    widths = list(range(1920, MIN_SIZE[0] - 1, -40)) + list(range(MIN_SIZE[0], 1921, 40))
    for width in widths:
        resize(win, (width, 800))
        modes.append(win.sidebar_compact)
        assert audit(win, page) == [], width
    # ни один элемент не скрывается/не показывается при изменении ширины (нет мерцания)
    assert recorder.events == []
    # меню сворачивается ровно один раз при уменьшении и разворачивается один раз при увеличении
    switches = sum(1 for a, b in zip(modes, modes[1:]) if a != b)
    assert switches == 2
    # компоновка детерминирована: тот же размер — та же геометрия, без «дрейфа»
    resize(win, (1920, 1080))
    assert {id(w): w.geometry() for w in controls} == geometry_wide
    before = {id(w): w.geometry() for w in controls}
    QApplication.processEvents()
    assert {id(w): w.geometry() for w in controls} == before
    close_window(win)


@pytest.mark.parametrize("scale", ["1.25", "1.5"])
def test_windows_scaling_layout(scale, tmp_path):
    """125 % и 150 %: разрешения экрана в физических пикселях → логический размер окна, аудит всех разделов."""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR=scale, IPINTEL_HOME=str(tmp_path),
               PYTHONIOENCODING="utf-8")
    proc = subprocess.run([sys.executable, str(ROOT / "tests" / "layout_probe.py")], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=300, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["dpr"] == pytest.approx(float(scale))
    assert len(report["sizes"]) == len(SIZES)
    assert report["problems"] == {}, report["problems"]
