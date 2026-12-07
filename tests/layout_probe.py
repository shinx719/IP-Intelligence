"""Запускается тестом в отдельном процессе с QT_SCALE_FACTOR: аудит компоновки всех разделов."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests import ui_helpers  # noqa: E402,F401  (offscreen и шрифты)
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv[:1])

from app.core.paths import db_path  # noqa: E402
from app.core.settings import Settings  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.state import AppState  # noqa: E402
from tests.layout_audit import PAGE_NAMES, SIZES, audit  # noqa: E402
from tests.ui_helpers import synthetic_results  # noqa: E402

scale = float(os.environ.get("QT_SCALE_FACTOR", "1"))
state = AppState(Settings(demo_mode=True), db_path())
win = MainWindow(state)
win.show()
win.results_page.model.set_results(synthetic_results(200))
win.results_page.refresh_now()
win.stats_page.refresh()
problems, sizes = {}, []
for physical in SIZES:
    logical = (max(win.minimumWidth(), round(physical[0] / scale)), max(win.minimumHeight(), round(physical[1] / scale)))
    win.resize(*logical)
    app.processEvents()
    sizes.append([win.width(), win.height()])
    for index, name in enumerate(PAGE_NAMES):
        win.navigate(index)
        found = audit(win)
        if found:
            problems[f"{physical[0]}x{physical[1]} {name}"] = found[:5]
print(json.dumps({"dpr": win.devicePixelRatioF(), "sizes": sizes, "problems": problems}, ensure_ascii=False))
state.shutdown()
