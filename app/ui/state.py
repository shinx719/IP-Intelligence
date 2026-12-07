"""Общее состояние приложения и управление фоновой проверкой (контроллер UI)."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from app.core.paths import data_dir, settings_path
from app.core.settings import Settings
from app.core.themes import ThemeStore
from app.database.repository import RateState, Repository, SessionStatus
from app.services import secrets
from app.services.checker import EngineConfig
from app.ui.theme import ThemeManager
from app.ui.worker import CheckWorker

log = logging.getLogger(__name__)


class AppState(QObject):
    settings_changed = Signal()
    session_loaded = Signal(int)  # открыта сессия (id) — результаты нужно перечитать
    result_updated = Signal(object)  # IPResult
    progress = Signal(int, int)
    rate_changed = Signal(object)  # RateState
    log_message = Signal(str)
    run_state_changed = Signal(str)  # running / paused / <итоговый статус>
    history_changed = Signal()
    run_started = Signal(int)  # id сессии
    run_finished = Signal(int, str)  # (id сессии, итоговый статус)

    def __init__(self, settings: Settings, db_path: Path):
        super().__init__()
        self.settings = settings
        self.db_path = db_path
        self.repo = Repository.open(db_path)
        self.repo.mark_interrupted_sessions()
        self.current_session_id: int | None = None
        self.worker: CheckWorker | None = None
        self.paused = False
        self.closed = False
        self.themes = ThemeManager(settings, ThemeStore(data_dir() / "themes"), self)

    # ---- настройки ----
    @property
    def lang(self) -> str:
        return self.settings.country_language

    def save_settings(self) -> None:
        self.settings.save(settings_path())
        self.settings_changed.emit()

    def rate_state(self) -> RateState:
        return self.repo.get_rate_state()

    # ---- сессии ----
    def load_session(self, session_id: int) -> None:
        self.current_session_id = session_id
        self.session_loaded.emit(session_id)

    def create_session(self, ips: list[str], name: str, force_refresh: bool = False) -> int:
        session_id = self.repo.create_session(
            name,
            ips,
            max_age_days=self.settings.max_age_days,
            verbose=self.settings.verbose,
            demo=self.settings.demo_mode,
            force_refresh=force_refresh,
        )
        self.history_changed.emit()
        return session_id

    # ---- выполнение ----
    @property
    def is_running(self) -> bool:
        """Проверка считается активной, пока не обработан сигнал завершения рабочего потока."""
        return self.worker is not None

    def start(self, session_id: int) -> str | None:
        """Запускает/продолжает проверку. Возвращает текст ошибки или None."""
        if self.is_running:
            return "Проверка уже выполняется"
        session = self.repo.get_session(session_id)
        if session is None:
            return "Сессия не найдена"
        api_key = None
        if not session.demo:
            api_key = secrets.get_api_key()
            if not api_key:
                return "API-ключ не задан. Укажите его в разделе «Настройки» или включите демо-режим."
        config = EngineConfig(
            concurrency=self.settings.concurrency,
            cache_ttl_hours=self.settings.cache_ttl_hours,
            demo=session.demo,
        )
        worker = CheckWorker(self.db_path, session_id, config, api_key)
        # Сигналы потока ставятся в очередь; после закрытия окна (БД закрыта) они отбрасываются
        worker.progress.connect(self._relay(self.progress))
        worker.result.connect(self._relay(self.result_updated))
        worker.rate.connect(self._relay(self.rate_changed))
        worker.log_message.connect(self._relay(self.log_message))
        worker.state.connect(self._on_worker_state)
        worker.completed.connect(self._on_worker_completed)
        self.worker = worker
        self.paused = False
        if self.current_session_id != session_id:
            self.load_session(session_id)
        worker.start()
        self.run_started.emit(session_id)
        self.run_state_changed.emit(SessionStatus.RUNNING)
        self.history_changed.emit()
        return None

    def pause(self) -> None:
        if self.worker:
            self.worker.pause()

    def resume(self) -> None:
        if self.worker:
            self.worker.resume()

    def stop(self) -> None:
        if self.worker:
            self.worker.stop()

    def _relay(self, signal):
        def forward(*args):
            if not self.closed:
                signal.emit(*args)
        return forward

    def _on_worker_state(self, status: str) -> None:
        if self.closed:
            return
        self.paused = status == SessionStatus.PAUSED
        self.run_state_changed.emit(status)

    def _on_worker_completed(self, status: str, message: str) -> None:
        if self.closed:
            return
        worker = self.worker
        self.worker = None
        self.paused = False
        if worker is not None:
            worker.wait(5000)
            worker.deleteLater()
        self.log_message.emit(message)
        self.run_state_changed.emit(status)
        self.history_changed.emit()
        if worker is not None:
            self.run_finished.emit(worker.session_id, status)

    def shutdown(self, timeout_ms: int = 15000) -> None:
        self.closed = True
        worker = self.worker
        if worker is not None:
            worker.blockSignals(True)  # окно закрывается: состояние сохраняет сам движок
            worker.stop()
            if not worker.wait(timeout_ms):
                log.warning("Рабочий поток не завершился за %d мс", timeout_ms)
            self.worker = None
        self.repo.close()
