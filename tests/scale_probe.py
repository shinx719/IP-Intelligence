"""Запускается тестом в отдельном процессе с QT_SCALE_FACTOR: проверка скроллбаров при масштабировании."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])

from app.core.paths import db_path  # noqa: E402
from app.core.settings import Settings  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.state import AppState  # noqa: E402
from tests.ui_helpers import synthetic_results  # noqa: E402

state = AppState(Settings(demo_mode=True), db_path())
win = MainWindow(state)
win.resize(1280, 800)
win.show()
win.navigate(1)
win.results_page.model.set_results(synthetic_results(1000))
win.results_page.refresh_now()
app.processEvents()
h = win.results_page.table.horizontalScrollBar()
v = win.results_page.table.verticalScrollBar()
start, length = h.handle_span()
press = QPoint(round(start + length / 2), 1)
QTest.mousePress(h, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press)
drag_started = h.is_dragging
QTest.mouseMove(h, press + QPoint(60, 0))
moved = h.value() > 0
QTest.mouseRelease(h, Qt.MouseButton.LeftButton)
print(json.dumps({
    "dpr": h.devicePixelRatioF(),
    "h_height": h.height(),
    "v_width": v.width(),
    "h_physical": h.grab().height(),
    "drag_started": drag_started,
    "moved": moved,
    "min_handle": v.handle_span()[1],
}))
state.shutdown()
