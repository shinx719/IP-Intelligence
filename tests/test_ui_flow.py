"""Сценарий проверки: автопереход к результатам, Ctrl+Enter, лимиты API при смене ключа."""

from tests.ui_helpers import DialogRecorder, close_window, make_window  # noqa: I001  (задаёт offscreen)

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from app.api.errors import AuthError
from app.api.ratelimit import RateLimitInfo
from app.core.models import CheckStatus, IPResult
from app.core.paths import db_path
from app.core.settings import Settings
from app.core.timeutil import utc_now, utc_now_iso
from app.database.repository import RateState, Repository, SessionStatus
from app.services import secrets
from tests.mock_api import VALID_KEY

pytestmark = pytest.mark.ui
CHECK, RESULTS, HISTORY, SETTINGS = 0, 1, 3, 4
IPS = [f"185.220.{i // 200}.{i % 200 + 1}" for i in range(40)]


@pytest.fixture
def dialogs(monkeypatch):
    return DialogRecorder(monkeypatch)


@pytest.fixture
def fake_api(monkeypatch):
    """Подмена AbuseIPDBClient в рабочем потоке: реальные запросы не отправляются."""
    calls = []

    class FakeClient:
        mode = "auth"

        def __init__(self, key, **kwargs):
            self.key = key

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        async def check(self, ip, max_age_days=90, verbose=True):
            calls.append(ip)
            raise AuthError("Ключ API отклонён (HTTP 401): test", 401, RateLimitInfo())

    monkeypatch.setattr("app.ui.worker.AbuseIPDBClient", FakeClient)
    return calls


def start(win, qtbot, ips=IPS):
    win.check_page.input.setPlainText("\n".join(ips))
    win.check_page.btn_start.click()
    qtbot.waitUntil(lambda: win.state.is_running, timeout=10000)


def wait_finished(win, qtbot, timeout=60000):
    qtbot.waitUntil(lambda: win.state.worker is None, timeout=timeout)


def api_settings(**kw):
    return Settings(demo_mode=False, **kw)


# ---------- автопереход к результатам ----------
def test_success_opens_results_without_modal(qtbot, dialogs):
    win = make_window(qtbot)
    start(win, qtbot)
    wait_finished(win, qtbot)
    assert win.stack.currentIndex() == RESULTS
    assert win.results_page.model.rowCount() == len(IPS)
    assert f"Сессия #{win.state.current_session_id}" in win.results_page.session_label.text()
    assert dialogs.calls == []  # никаких модальных окон об успехе
    close_window(win)


def test_all_from_cache_opens_results(qtbot, dialogs, fake_api):
    secrets.set_api_key(VALID_KEY)
    repo = Repository.open(db_path())
    for ip in IPS[:10]:
        repo.cache_put(IPResult(ip=ip, status=CheckStatus.OK, score=5, checked_at=utc_now_iso()),
                       max_age_days=90, verbose=True)
    repo.close()
    win = make_window(qtbot, api_settings())
    start(win, qtbot, IPS[:10])
    wait_finished(win, qtbot)
    assert fake_api == []  # ни одного запроса к API
    assert win.stack.currentIndex() == RESULTS
    assert all(r.status == CheckStatus.CACHED for r in win.results_page.model.results())
    assert dialogs.calls == []
    close_window(win)


def test_pause_and_stop_do_not_switch(qtbot, dialogs):
    win = make_window(qtbot)
    start(win, qtbot, [f"45.33.{i // 200}.{i % 200 + 1}" for i in range(150)])
    qtbot.waitUntil(lambda: win.check_page.progress.value() >= 5, timeout=10000)
    win.check_page.btn_pause.click()
    qtbot.waitUntil(lambda: win.state.paused, timeout=5000)
    qtbot.wait(500)
    assert win.stack.currentIndex() == CHECK
    win.check_page.btn_stop.click()
    wait_finished(win, qtbot)
    sid = win.state.current_session_id
    assert win.state.repo.get_session(sid).status == SessionStatus.STOPPED
    assert win.stack.currentIndex() == CHECK
    close_window(win)


def test_limit_exhausted_does_not_switch(qtbot, dialogs, fake_api):
    secrets.set_api_key(VALID_KEY)
    repo = Repository.open(db_path())
    repo.save_rate_state(RateState(limit=1000, remaining=0, reset_at=utc_now().timestamp() + 3600,
                                   day=utc_now().date().isoformat()))
    repo.close()
    win = make_window(qtbot, api_settings())
    start(win, qtbot, IPS[:5])
    wait_finished(win, qtbot)
    assert win.state.repo.get_session(win.state.current_session_id).status == SessionStatus.LIMIT
    assert fake_api == []
    assert win.stack.currentIndex() == CHECK
    close_window(win)


def test_critical_error_does_not_switch(qtbot, dialogs, fake_api):
    secrets.set_api_key(VALID_KEY)
    win = make_window(qtbot, api_settings())
    start(win, qtbot, IPS[:5])
    wait_finished(win, qtbot)
    assert win.state.repo.get_session(win.state.current_session_id).status == SessionStatus.AUTH_ERROR
    assert fake_api  # запрос был, ответ — 401
    assert win.stack.currentIndex() == CHECK
    close_window(win)


def test_user_navigation_during_run_is_respected(qtbot, dialogs):
    win = make_window(qtbot)
    start(win, qtbot)
    win.navigate(HISTORY)  # пользователь ушёл в другой раздел
    wait_finished(win, qtbot)
    assert win.stack.currentIndex() == HISTORY
    close_window(win)


def test_option_disabled_keeps_page(qtbot, dialogs):
    win = make_window(qtbot, Settings(demo_mode=True, auto_open_results=False))
    start(win, qtbot)
    wait_finished(win, qtbot)
    assert win.state.repo.get_session(win.state.current_session_id).status == SessionStatus.COMPLETED
    assert win.stack.currentIndex() == CHECK
    close_window(win)


def test_auto_open_setting_default_and_persisted(qtbot, dialogs):
    assert Settings().auto_open_results is True
    win = make_window(qtbot)
    page = win.settings_page
    assert page.auto_open.isChecked()
    page.auto_open.setChecked(False)
    page.btn_save.click()
    assert Settings.load(db_path().parent / "settings.json").auto_open_results is False
    close_window(win)


@pytest.mark.parametrize("key, modifiers", [
    (Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier),
    (Qt.Key.Key_Enter, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.KeypadModifier),
])
def test_ctrl_enter_starts_check(qtbot, dialogs, key, modifiers):
    win = make_window(qtbot)
    win.check_page.input.setPlainText("\n".join(IPS[:5]))
    win.check_page.input.setFocus()
    QTest.keyClick(win.check_page.input, key, modifiers)
    qtbot.waitUntil(lambda: win.state.is_running or win.state.current_session_id is not None, timeout=10000)
    wait_finished(win, qtbot)
    assert win.state.repo.get_session(win.state.current_session_id).total == 5
    assert win.check_page.input.toPlainText().count("\n") == 4  # перевод строки не вставлен
    close_window(win)


# ---------- лимиты API ----------
def fake_verify(monkeypatch, responses: dict):
    async def verify(key, **kwargs):
        ok, rate = responses[key]
        return ok, "Ключ действителен" if ok else "Ключ API отклонён (HTTP 401)", rate
    monkeypatch.setattr("app.ui.settings_page.verify_key", verify)


def test_key_replacement_resets_and_resyncs_limits(qtbot, dialogs, monkeypatch):
    key_a, key_b = "A" * 80, "B" * 80
    fake_verify(monkeypatch, {
        key_a: (True, RateLimitInfo(limit=1000, remaining=10)),
        key_b: (True, RateLimitInfo(limit=50000, remaining=49990, reset_at=utc_now().timestamp() + 600)),
    })
    win = make_window(qtbot, api_settings())
    page = win.settings_page
    assert win.limit_value.text() == "Не синхронизировано"
    page.key_edit.setText(key_a)
    page.btn_save_key.click()
    page.btn_test_key.click()
    qtbot.waitUntil(lambda: win.limit_value.text() == "10 / 1000", timeout=5000)

    # смена аккаунта: значения прежнего ключа сбрасываются, а не смешиваются
    page.key_edit.setText(key_b)
    page.btn_save_key.click()
    assert win.limit_value.text() == "Не синхронизировано"
    state = win.state.rate_state()
    assert state.limit is None and state.remaining is None and state.used_today == 0
    page.btn_test_key.click()
    qtbot.waitUntil(lambda: win.limit_value.text() == "49990 / 50000", timeout=5000)  # любой тариф
    close_window(win)


def test_same_key_resave_keeps_limits_and_delete_resets(qtbot, dialogs, monkeypatch):
    secrets.set_api_key(VALID_KEY)
    repo = Repository.open(db_path())
    repo.save_rate_state(RateState(limit=3000, remaining=2500, day=utc_now().date().isoformat()))
    repo.close()
    win = make_window(qtbot, api_settings())
    assert win.limit_value.text() == "2500 / 3000"
    win.settings_page.key_edit.setText(VALID_KEY)
    win.settings_page.btn_save_key.click()
    assert win.limit_value.text() == "2500 / 3000"
    win.settings_page.btn_delete_key.click()
    assert secrets.get_api_key() is None
    assert win.limit_value.text() == "Не синхронизировано"
    close_window(win)


def test_unsaved_key_test_does_not_touch_saved_limits(qtbot, dialogs, monkeypatch):
    secrets.set_api_key(VALID_KEY)
    other = "C" * 80
    fake_verify(monkeypatch, {other: (True, RateLimitInfo(limit=100, remaining=1))})
    repo = Repository.open(db_path())
    repo.save_rate_state(RateState(limit=3000, remaining=2500, day=utc_now().date().isoformat()))
    repo.close()
    win = make_window(qtbot, api_settings())
    win.settings_page.key_edit.setText(other)
    win.settings_page.btn_test_key.click()
    qtbot.waitUntil(lambda: "ключ не сохранён" in win.settings_page.key_status.text(), timeout=5000)
    assert win.limit_value.text() == "2500 / 3000"
    close_window(win)


def test_no_rate_headers_shows_not_synced(qtbot, dialogs, monkeypatch):
    secrets.set_api_key(VALID_KEY)
    fake_verify(monkeypatch, {VALID_KEY: (True, RateLimitInfo())})
    win = make_window(qtbot, api_settings())
    win.settings_page.btn_test_key.click()
    qtbot.waitUntil(lambda: "Не синхронизировано" in win.settings_page.key_status.text(), timeout=5000)
    assert win.limit_value.text() == "Не синхронизировано"
    assert win.state.rate_state().used_today == 1
    close_window(win)


def test_key_change_blocked_while_running(qtbot, dialogs):
    secrets.set_api_key(VALID_KEY)
    win = make_window(qtbot)  # демо-проверка идёт, ключ менять нельзя
    start(win, qtbot, [f"91.198.{i // 200}.{i % 200 + 1}" for i in range(150)])
    win.settings_page.key_edit.setText("D" * 80)
    win.settings_page.btn_save_key.click()
    win.settings_page.btn_delete_key.click()
    assert secrets.get_api_key() == VALID_KEY
    assert [c for c in dialogs.calls if c[0] == "information"]
    close_window(win)
