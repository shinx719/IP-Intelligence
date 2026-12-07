"""Тесты графического интерфейса в демо-режиме (без сети и без API-ключа)."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402

from app.core.columns import COLUMNS  # noqa: E402
from app.core.paths import db_path  # noqa: E402
from app.core.settings import Settings  # noqa: E402
from app.database.repository import Repository, SessionStatus  # noqa: E402
from app.services import secrets  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.state import AppState  # noqa: E402
from tests.mock_api import VALID_KEY  # noqa: E402

pytestmark = pytest.mark.ui

IPS_TEXT = "\n".join(f"185.220.{i // 200}.{i % 200 + 1}" for i in range(80)) + "\n10.0.0.1\n999.1.1.1\n"


@pytest.fixture
def window(qtbot, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    state = AppState(Settings(demo_mode=True), db_path())
    win = MainWindow(state)
    qtbot.addWidget(win)
    win.resize(1920, 1080)
    win.show()
    qtbot.waitExposed(win)
    yield win
    if state.is_running:
        state.stop()
        state.worker.wait(10000)


def start_demo(win, qtbot, text=IPS_TEXT):
    win.check_page.input.setPlainText(text)
    win.check_page.btn_start.click()
    qtbot.waitUntil(lambda: win.state.is_running, timeout=10000)


def test_layout_1920x1080(window):
    assert window.width() == 1920
    assert window.results_page.model.columnCount() == len(COLUMNS) == 17
    for idx in range(5):
        window.navigate(idx)
        assert window.stack.currentIndex() == idx
    assert window.demo_badge.isVisible()


def test_full_demo_run_results_and_filters(window, qtbot):
    start_demo(window, qtbot)
    qtbot.waitUntil(lambda: not window.state.is_running, timeout=60000)
    page = window.results_page
    assert page.model.rowCount() == 80
    assert all(r.is_checked for r in page.model.results())
    assert "Обработано: 80 из 80" in window.check_page.counter.text()
    assert "исключено: 1" in window.check_page.summary_label.text()
    assert "некорректных: 1" in window.check_page.summary_label.text()

    page.btn_suspicious.click()
    suspicious = page.filtered_results()
    assert suspicious and all(r.score >= 25 for r in suspicious)
    country = page.country_combo.itemData(1)
    page.country_combo.setCurrentIndex(1)
    assert all((r.country_code or "") == country for r in page.filtered_results())
    page.reset_filters()
    assert page.proxy.rowCount() == 80
    page.search.setText(page.model.result_at(0).ip)
    assert page.proxy.rowCount() >= 1
    page.reset_filters()

    page.table.sortByColumn(1, Qt.SortOrder.AscendingOrder)
    scores = [page.model.result_at(page.proxy.mapToSource(page.proxy.index(i, 0)).row()).score
              for i in range(page.proxy.rowCount())]
    assert scores == sorted(scores)

    page.table.selectRow(0)
    page.copy_selected_ips()
    from PySide6.QtWidgets import QApplication
    assert QApplication.clipboard().text() == page.selected_results()[0].ip

    window.stats_page.refresh()
    assert window.stats_page.card_total.value_label.text() == "80"
    window.history_page.refresh()
    assert window.history_page.table.rowCount() == 1


def test_column_visibility_persisted(window):
    action = window.results_page.columns_menu.actions()[7]  # Hostname
    action.setChecked(False)
    assert window.results_page.table.isColumnHidden(7)
    assert "hostnames" in Settings.load(db_path().parent / "settings.json").hidden_columns


def test_pause_resume_and_ui_responsive(window, qtbot):
    ticks = []
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(time.perf_counter()))
    timer.start(20)
    start_demo(window, qtbot, "\n".join(f"45.33.{i // 200}.{i % 200 + 1}" for i in range(150)))
    page = window.check_page
    qtbot.waitUntil(lambda: page.progress.value() >= 10, timeout=10000)
    page.btn_pause.click()
    qtbot.waitUntil(lambda: window.state.paused, timeout=5000)
    qtbot.wait(600)
    frozen = page.progress.value()
    qtbot.wait(800)
    assert page.progress.value() == frozen
    assert page.btn_resume.isEnabled() and not page.btn_pause.isEnabled()
    page.btn_resume.click()
    qtbot.waitUntil(lambda: not window.state.is_running, timeout=60000)
    timer.stop()
    assert page.progress.value() == 150
    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    worst = max(range(len(gaps)), key=gaps.__getitem__)
    assert gaps[worst] < 0.5, f"UI stalled {gaps[worst]:.2f}s at tick {worst}/{len(gaps)}"


def test_stop_then_continue_after_restart(window, qtbot):
    start_demo(window, qtbot, "\n".join(f"91.198.{i // 200}.{i % 200 + 1}" for i in range(120)))
    qtbot.waitUntil(lambda: window.check_page.progress.value() >= 5, timeout=10000)
    sid = window.state.worker.session_id
    window.close()  # закрытие во время проверки (подтверждение замокано)
    repo = Repository.open(db_path())
    info = repo.get_session(sid)
    assert info.pending > 0 and info.status in (SessionStatus.STOPPED, SessionStatus.PAUSED)
    # «повторный запуск приложения»
    state2 = AppState(Settings(demo_mode=True), db_path())
    win2 = MainWindow(state2)
    qtbot.addWidget(win2)
    assert win2.check_page.banner.isVisibleTo(win2.check_page)
    assert state2.current_session_id == sid
    win2.check_page.banner_resume.click()
    qtbot.waitUntil(lambda: not state2.is_running and state2.worker is None, timeout=60000)
    assert repo.get_session(sid).pending == 0
    state2.shutdown()
    repo.close()


def test_settings_api_key_ui(window, qtbot):
    page = window.settings_page
    page.key_edit.setText(VALID_KEY)
    page.btn_save_key.click()
    assert secrets.get_api_key() == VALID_KEY
    assert page.key_edit.text() == ""  # ключ не остаётся в поле
    assert "сохранён" in page.key_status.text()
    page.max_age.setValue(30)
    page.btn_save.click()
    assert Settings.load(db_path().parent / "settings.json").max_age_days == 30
    page.theme.setCurrentIndex(page.theme.findData("light"))  # список тем расширен в 1.3
    page.btn_save.click()
    assert window.state.settings.theme == "light"
