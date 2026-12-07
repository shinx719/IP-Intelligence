"""Выполнение коротких фоновых задач (импорт, экспорт, проверка ключа) без блокировки UI."""

from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

log = logging.getLogger(__name__)
_active: set["_Task"] = set()


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any]):
        super().__init__()
        self.setAutoDelete(False)
        self.fn = fn
        self.signals = _Signals()

    def run(self) -> None:
        try:
            result = self.fn()
        except Exception as exc:  # ошибка передаётся в UI-поток
            log.exception("Ошибка фоновой задачи")
            self.signals.failed.emit(str(exc) or type(exc).__name__)
        else:
            self.signals.done.emit(result)


def run_in_background(
    fn: Callable[[], Any],
    on_done: Callable[[Any], None],
    on_error: Callable[[str], None] | None = None,
) -> None:
    task = _Task(fn)
    _active.add(task)

    def finish_ok(result: Any) -> None:
        _active.discard(task)
        on_done(result)

    def finish_err(message: str) -> None:
        _active.discard(task)
        if on_error:
            on_error(message)

    task.signals.done.connect(finish_ok)
    task.signals.failed.connect(finish_err)
    QThreadPool.globalInstance().start(task)
