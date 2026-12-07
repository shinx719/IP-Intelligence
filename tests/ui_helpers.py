"""Общие помощники GUI-тестов."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# offscreen-платформе нужны настоящие шрифты Windows, иначе метрики текста (обрезание, переносы) недостоверны
_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
if os.path.isdir(_fonts):
    os.environ.setdefault("QT_QPA_FONTDIR", _fonts)

from PySide6.QtWidgets import QMessageBox  # noqa: E402

from app.core.models import CheckStatus, IPResult  # noqa: E402
from app.core.paths import db_path  # noqa: E402
from app.core.settings import Settings  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.state import AppState  # noqa: E402


class DialogRecorder:
    """Подменяет модальные окна QMessageBox и записывает их вызовы."""

    def __init__(self, monkeypatch, answer=QMessageBox.StandardButton.Yes):
        self.calls: list[tuple[str, str]] = []
        for name in ("information", "warning", "critical", "question"):
            monkeypatch.setattr(QMessageBox, name, self._make(name, answer))

    def _make(self, name, answer):
        def handler(*args, **kwargs):
            title = args[1] if len(args) > 1 else ""
            self.calls.append((name, str(title)))
            return answer
        return handler


def make_window(qtbot, settings: Settings | None = None, size=(1920, 1080)) -> MainWindow:
    state = AppState(settings or Settings(demo_mode=True), db_path())
    win = MainWindow(state)
    qtbot.addWidget(win)
    win.resize(*size)
    win.show()
    qtbot.waitExposed(win)
    return win


def close_window(win: MainWindow) -> None:
    if not win.state.closed:
        win.state.shutdown()


def synthetic_results(n: int) -> list[IPResult]:
    return [
        IPResult(ip=f"8.{i // 250}.{i % 250}.{i % 7 + 1}", status=CheckStatus.OK, score=i % 101,
                 country_code=("DE", "US", "RU", "KZ")[i % 4], isp=f"ISP {i % 9}", domain=f"d{i}.example",
                 hostnames=[f"h{i}.example"], total_reports=i, distinct_users=i // 2,
                 checked_at="2026-12-07T10:00:00+00:00")
        for i in range(n)
    ]
