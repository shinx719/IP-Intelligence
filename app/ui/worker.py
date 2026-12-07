"""QThread с собственным asyncio-циклом для движка проверки. UI-поток не блокируется."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from app.api.client import AbuseIPDBClient
from app.api.demo import DemoClient
from app.database.repository import SessionStatus
from app.services.checker import CheckEngine, EngineConfig

log = logging.getLogger(__name__)


class CheckWorker(QThread):
    progress = Signal(int, int)
    result = Signal(object)
    rate = Signal(object)
    log_message = Signal(str)
    state = Signal(str)
    completed = Signal(str, str)  # (статус сессии, сообщение)

    def __init__(self, db_path: Path, session_id: int, config: EngineConfig, api_key: str | None, parent=None):
        super().__init__(parent)
        self.db_path = db_path
        self.session_id = session_id
        self.config = config
        self._api_key = api_key
        self._engine: CheckEngine | None = None
        self._pause_requested = False
        self._stop_requested = False

    def __repr__(self) -> str:
        return f"CheckWorker(session={self.session_id})"

    # EngineEvents
    def on_progress(self, done: int, total: int) -> None:
        self.progress.emit(done, total)

    def on_result(self, result) -> None:
        self.result.emit(result)

    def on_rate(self, state) -> None:
        self.rate.emit(state)

    def on_log(self, message: str) -> None:
        self.log_message.emit(message)

    def on_state(self, status: str) -> None:
        self.state.emit(status)

    # управление из UI-потока
    def pause(self) -> None:
        self._pause_requested = True
        if self._engine:
            self._engine.pause()

    def resume(self) -> None:
        self._pause_requested = False
        if self._engine:
            self._engine.resume()

    def stop(self) -> None:
        self._stop_requested = True
        if self._engine:
            self._engine.stop()

    def run(self) -> None:
        try:
            status, message = asyncio.run(self._main())
        except Exception as exc:
            log.exception("Сбой рабочего потока проверки")
            status, message = SessionStatus.ERROR, f"Внутренняя ошибка: {type(exc).__name__}"
        self.completed.emit(status, message)

    async def _main(self) -> tuple[str, str]:
        client = DemoClient() if self.config.demo else AbuseIPDBClient(self._api_key or "")
        async with client:
            engine = CheckEngine(self.db_path, self.session_id, client, self.config, events=self)
            self._engine = engine
            if self._pause_requested:
                engine.pause()
            if self._stop_requested:
                engine.stop()
            status = await engine.run()
            return status, engine.final_message or SessionStatus.label(status)
