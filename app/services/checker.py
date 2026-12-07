"""Движок проверки: очередь из SQLite, кэш, параллельность ≤ 5, пауза/стоп, учёт лимита.

Не зависит от Qt. События передаются через объект events (см. EngineEvents).
Все ожидающие адреса хранятся в БД со статусом pending, поэтому проверку можно
продолжить после остановки, исчерпания лимита, потери сети или перезапуска приложения.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.api.errors import (
    ApiError,
    AuthError,
    FatalApiError,
    NetworkUnavailableError,
    QuotaExceededError,
    TlsError,
)
from app.api.ratelimit import RateLimitInfo
from app.core.models import CheckStatus, IPResult
from app.core.normalize import normalize_check_data
from app.core.settings import MAX_CONCURRENCY
from app.core.timeutil import utc_now, utc_now_iso
from app.database.repository import RateState, Repository, SessionStatus

log = logging.getLogger(__name__)


class CheckClient(Protocol):
    async def check(self, ip: str, max_age_days: int = 90, verbose: bool = True) -> tuple[dict[str, Any], RateLimitInfo]: ...


class EngineEvents(Protocol):
    def on_progress(self, done: int, total: int) -> None: ...
    def on_result(self, result: IPResult) -> None: ...
    def on_rate(self, state: RateState) -> None: ...
    def on_log(self, message: str) -> None: ...
    def on_state(self, status: str) -> None: ...


class NullEvents:
    def on_progress(self, done, total): pass
    def on_result(self, result): pass
    def on_rate(self, state): pass
    def on_log(self, message): pass
    def on_state(self, status): pass


@dataclass
class EngineConfig:
    concurrency: int = MAX_CONCURRENCY
    cache_ttl_hours: int = 24
    demo: bool = False


class CheckEngine:
    def __init__(
        self,
        db_path: Path | str,
        session_id: int,
        client: CheckClient,
        config: EngineConfig,
        events: EngineEvents | None = None,
    ):
        self.db_path = db_path
        self.session_id = session_id
        self.client = client
        self.config = config
        self.events = events or NullEvents()
        self._resume_event = asyncio.Event()
        self._resume_event.set()
        self._stop_requested = False
        self._fatal_status: str | None = None
        self._fatal_message: str | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._tasks: list[asyncio.Task] = []
        self._done = 0
        self._total = 0
        self.final_message: str | None = None

    # ---- управление (потокобезопасно) ----
    def _call(self, fn) -> None:
        if self._loop is not None and self._loop.is_running():
            self._loop.call_soon_threadsafe(fn)
        else:
            fn()

    def pause(self) -> None:
        self._call(self._do_pause)

    def resume(self) -> None:
        self._call(self._do_resume)

    def stop(self) -> None:
        self._call(self._do_stop)

    def _do_pause(self) -> None:
        if not self._stop_requested and self._resume_event.is_set():
            self._resume_event.clear()
            self._set_status(SessionStatus.PAUSED, "Проверка приостановлена пользователем")
            self.events.on_log("Пауза: текущие запросы будут завершены, новые не отправляются")

    def _do_resume(self) -> None:
        if not self._resume_event.is_set():
            self._set_status(SessionStatus.RUNNING)
            self._resume_event.set()
            self.events.on_log("Проверка продолжена")

    def _do_stop(self) -> None:
        self._stop_requested = True
        self._resume_event.set()  # разблокировать ожидающие рабочие задачи
        for task in self._tasks:  # прервать текущие запросы: их IP остаются в очереди
            task.cancel()

    # ---- выполнение ----
    def _set_status(self, status: str, message: str | None = None) -> None:
        if self._repo is not None:
            self._repo.set_session_status(self.session_id, status, message)
        self.events.on_state(status)

    _repo: Repository | None = None

    async def run(self) -> str:
        self._loop = asyncio.get_running_loop()
        self._repo = repo = Repository.open(self.db_path)
        try:
            return await self._run(repo)
        finally:
            repo.close()
            self._repo = None

    async def _run(self, repo: Repository) -> str:
        session = repo.get_session(self.session_id)
        if session is None:
            raise ValueError(f"Сессия {self.session_id} не найдена")
        self._max_age = session.max_age_days
        self._verbose = session.verbose
        self._total = session.total
        pending = repo.pending_ips(self.session_id)
        self._done = self._total - len(pending)
        self._rate = repo.get_rate_state() if not self.config.demo else RateState()
        self.events.on_progress(self._done, self._total)
        if not self.config.demo:
            self.events.on_rate(self._rate)

        if not self._resume_event.is_set():
            self._set_status(SessionStatus.PAUSED, "Проверка приостановлена")
        else:
            self._set_status(SessionStatus.RUNNING)

        # 1. Кэш (без расхода лимита)
        if not session.force_refresh and not self.config.demo:
            remaining_ips = []
            for ip in pending:
                cached = repo.cache_get(
                    ip, max_age_days=self._max_age, verbose=self._verbose, ttl_hours=self.config.cache_ttl_hours
                )
                if cached is None:
                    remaining_ips.append(ip)
                    continue
                cached.status = CheckStatus.CACHED
                cached.ip = ip
                repo.save_item_result(self.session_id, cached)
                self._done += 1
                self.events.on_result(cached)
            if len(remaining_ips) != len(pending):
                self.events.on_log(f"Из кэша: {len(pending) - len(remaining_ips)} адрес(ов)")
                self.events.on_progress(self._done, self._total)
            pending = remaining_ips

        # 2. Известно, что лимит исчерпан до момента сброса — не отправляем запросы
        if pending and not self.config.demo and self._quota_exhausted():
            self._fatal_status = SessionStatus.LIMIT
            self._fatal_message = "Дневной лимит API исчерпан. Проверка продолжится после сброса лимита."
            pending = []

        if pending:
            queue: asyncio.Queue[str] = asyncio.Queue()
            for ip in pending:
                queue.put_nowait(ip)
            workers = max(1, min(self.config.concurrency, MAX_CONCURRENCY))
            self.events.on_log(f"Запуск: {len(pending)} адрес(ов) к проверке, параллельно до {workers}")
            self._tasks = [asyncio.create_task(self._worker(queue)) for _ in range(workers)]
            if self._stop_requested:
                for task in self._tasks:
                    task.cancel()
            results = await asyncio.gather(*self._tasks, return_exceptions=True)
            self._tasks = []
            for res in results:
                if isinstance(res, Exception):
                    log.error("Рабочая задача завершилась с ошибкой: %r", res)

        remaining = len(repo.pending_ips(self.session_id))
        if self._fatal_status:
            status, message = self._fatal_status, self._fatal_message
        elif remaining == 0:
            status, message = SessionStatus.COMPLETED, "Проверка завершена"
        elif self._stop_requested:
            status, message = SessionStatus.STOPPED, f"Остановлено пользователем. Осталось: {remaining}"
        else:
            status, message = SessionStatus.PAUSED, f"Осталось: {remaining}"
        self.final_message = message
        self._set_status(status, message)
        return status

    def _quota_exhausted(self) -> bool:
        rate = self._rate
        if rate.remaining is None or rate.remaining > 0:
            return False
        # Время сброса неизвестно — допускается один пробный запрос: API ответит 429 с X-RateLimit-Reset
        return rate.reset_at is not None and rate.reset_at > utc_now().timestamp()

    def _update_rate(self, info: RateLimitInfo | None) -> None:
        if self.config.demo or info is None:
            return
        self._rate.merge(info)
        assert self._repo is not None
        self._repo.save_rate_state(self._rate)
        self.events.on_rate(self._rate)

    def _count_request(self) -> None:
        if not self.config.demo:
            self._rate.count_request()

    def _set_fatal(self, status: str, message: str) -> None:
        if self._fatal_status is None:
            self._fatal_status, self._fatal_message = status, message
            self.events.on_log(message)

    async def _worker(self, queue: asyncio.Queue[str]) -> None:
        assert self._repo is not None
        repo = self._repo
        while True:
            await self._resume_event.wait()
            if self._stop_requested or self._fatal_status:
                return
            if not self.config.demo and self._quota_exhausted():
                self._set_fatal(SessionStatus.LIMIT, "Дневной лимит API исчерпан. Очередь сохранена.")
                return
            try:
                ip = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            self._count_request()
            try:
                data, info = await self.client.check(ip, max_age_days=self._max_age, verbose=self._verbose)
            except AuthError as exc:
                self._update_rate(exc.rate)
                self._set_fatal(SessionStatus.AUTH_ERROR, f"{exc}. Проверьте ключ в настройках.")
                return
            except QuotaExceededError as exc:
                rate = exc.rate or RateLimitInfo()
                if rate.remaining is None:
                    rate.remaining = 0
                self._update_rate(rate)
                self._set_fatal(SessionStatus.LIMIT, f"{exc}. Очередь сохранена, продолжите после сброса лимита.")
                return
            except (NetworkUnavailableError, TlsError) as exc:
                self._set_fatal(SessionStatus.NETWORK, f"{exc}. Проверка приостановлена, очередь сохранена.")
                return
            except FatalApiError as exc:
                self._set_fatal(SessionStatus.ERROR, str(exc))
                return
            except ApiError as exc:
                self._update_rate(exc.rate)
                result = IPResult(ip=ip, status=CheckStatus.ERROR, error=str(exc), checked_at=utc_now_iso(),
                                  demo=self.config.demo)
            except Exception as exc:  # непредвиденная ошибка не должна останавливать весь пакет
                log.exception("Непредвиденная ошибка при проверке %s", ip)
                result = IPResult(ip=ip, status=CheckStatus.ERROR, error=f"Внутренняя ошибка: {type(exc).__name__}",
                                  checked_at=utc_now_iso(), demo=self.config.demo)
            else:
                self._update_rate(info)
                result = normalize_check_data(ip, data, verbose=self._verbose, checked_at=utc_now_iso())
                result.demo = self.config.demo
                repo.cache_put(result, max_age_days=self._max_age, verbose=self._verbose)
            repo.save_item_result(self.session_id, result)
            self._done += 1
            self.events.on_result(result)
            self.events.on_progress(self._done, self._total)
