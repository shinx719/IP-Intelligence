"""Операции с сессиями проверок, очередью, кэшем и состоянием лимита API."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from app.core.models import CheckStatus, IPResult
from app.core.timeutil import parse_iso, utc_now, utc_now_iso
from app.database.db import Database


class SessionStatus:
    NEW = "new"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    LIMIT = "limit"
    AUTH_ERROR = "auth_error"
    NETWORK = "network"
    ERROR = "error"
    COMPLETED = "completed"

    LABELS = {
        NEW: "Новая",
        RUNNING: "Выполняется",
        PAUSED: "Пауза",
        STOPPED: "Остановлена",
        LIMIT: "Исчерпан лимит API",
        AUTH_ERROR: "Ошибка ключа API",
        NETWORK: "Нет соединения",
        ERROR: "Ошибка",
        COMPLETED: "Завершена",
    }

    @classmethod
    def label(cls, status: str) -> str:
        return cls.LABELS.get(status, status)


@dataclass
class SessionInfo:
    id: int
    name: str
    created_at: str
    updated_at: str
    max_age_days: int
    verbose: bool
    force_refresh: bool
    demo: bool
    status: str
    message: str | None
    total: int = 0
    pending: int = 0
    checked: int = 0
    errors: int = 0

    @property
    def is_unfinished(self) -> bool:
        return self.pending > 0 and self.status != SessionStatus.COMPLETED


@dataclass
class RateState:
    limit: int | None = None
    remaining: int | None = None
    reset_at: float | None = None  # epoch seconds
    used_today: int = 0
    day: str | None = None  # UTC-дата для used_today

    def count_request(self) -> None:
        today = utc_now().date().isoformat()
        if self.day != today:
            self.day, self.used_today = today, 0
        self.used_today += 1

    @property
    def synced(self) -> bool:
        """Есть актуальный остаток лимита, полученный от AbuseIPDB."""
        return self.remaining is not None

    def _same_window(self, info) -> bool:
        """Ответ относится к тому же лимитному окну, что и сохранённое состояние."""
        if self.remaining is None or self.limit is None:
            return False
        if info.limit is not None and info.limit != self.limit:
            return False  # другой тариф/аккаунт
        if info.reset_at is not None and self.reset_at is not None and info.reset_at != self.reset_at:
            return False
        now = utc_now()
        if self.reset_at is not None and self.reset_at <= now.timestamp():
            return False
        return self.day in (None, now.date().isoformat())

    def merge(self, info) -> None:
        """Учитывает заголовки лимитов ответа API (объект с limit/remaining/reset_at/retry_after).

        Параллельные ответы приходят в произвольном порядке: в пределах одного окна лимита
        остаток может только уменьшаться, поэтому берётся минимум.
        """
        same_window = self._same_window(info)
        if info.limit is not None:
            self.limit = info.limit
        if info.remaining is not None:
            self.remaining = min(self.remaining, info.remaining) if same_window else info.remaining
        if info.reset_at is not None:
            self.reset_at = info.reset_at
        elif info.retry_after is not None and info.remaining == 0:
            self.reset_at = utc_now().timestamp() + info.retry_after


class Repository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    @classmethod
    def open(cls, path: Path | str) -> "Repository":
        return cls(Database(path).connect())

    def close(self) -> None:
        self.conn.close()

    # ---------- sessions ----------
    def create_session(
        self,
        name: str,
        ips: list[str],
        *,
        max_age_days: int,
        verbose: bool,
        demo: bool,
        force_refresh: bool = False,
    ) -> int:
        now = utc_now_iso()
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO sessions(name, created_at, updated_at, max_age_days, verbose, force_refresh, demo, status)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (name, now, now, max_age_days, int(verbose), int(force_refresh), int(demo), SessionStatus.NEW),
            )
            session_id = int(cur.lastrowid)
            self.conn.executemany(
                "INSERT OR IGNORE INTO session_items(session_id, position, ip, status) VALUES (?,?,?,?)",
                [(session_id, pos, ip, CheckStatus.PENDING) for pos, ip in enumerate(ips)],
            )
        return session_id

    def set_session_status(self, session_id: int, status: str, message: str | None = None) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE sessions SET status=?, message=?, updated_at=? WHERE id=?",
                (status, message, utc_now_iso(), session_id),
            )

    def delete_session(self, session_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))

    def _session_query(self, where: str = "", params: tuple = ()) -> list[SessionInfo]:
        rows = self.conn.execute(
            f"""
            SELECT s.*,
                   COUNT(i.ip) AS total,
                   SUM(CASE WHEN i.status='pending' THEN 1 ELSE 0 END) AS pending,
                   SUM(CASE WHEN i.status IN ('ok','cached') THEN 1 ELSE 0 END) AS checked,
                   SUM(CASE WHEN i.status='error' THEN 1 ELSE 0 END) AS errors
            FROM sessions s LEFT JOIN session_items i ON i.session_id = s.id
            {where}
            GROUP BY s.id ORDER BY s.id DESC
            """,
            params,
        ).fetchall()
        return [
            SessionInfo(
                id=r["id"],
                name=r["name"],
                created_at=r["created_at"],
                updated_at=r["updated_at"],
                max_age_days=r["max_age_days"],
                verbose=bool(r["verbose"]),
                force_refresh=bool(r["force_refresh"]),
                demo=bool(r["demo"]),
                status=r["status"],
                message=r["message"],
                total=r["total"] or 0,
                pending=r["pending"] or 0,
                checked=r["checked"] or 0,
                errors=r["errors"] or 0,
            )
            for r in rows
        ]

    def list_sessions(self) -> list[SessionInfo]:
        return self._session_query()

    def get_session(self, session_id: int) -> SessionInfo | None:
        found = self._session_query("WHERE s.id=?", (session_id,))
        return found[0] if found else None

    def latest_unfinished_session(self) -> SessionInfo | None:
        for info in self._session_query("WHERE s.status != 'completed'"):
            if info.pending > 0:
                return info
        return None

    def mark_interrupted_sessions(self) -> None:
        """После аварийного завершения сессии в статусе running переводятся в paused."""
        with self.conn:
            self.conn.execute(
                "UPDATE sessions SET status=?, message=? WHERE status=?",
                (SessionStatus.PAUSED, "Проверка была прервана при закрытии приложения", SessionStatus.RUNNING),
            )

    # ---------- items ----------
    def session_results(self, session_id: int) -> list[IPResult]:
        rows = self.conn.execute(
            "SELECT ip, status, result_json FROM session_items WHERE session_id=? ORDER BY position",
            (session_id,),
        ).fetchall()
        results = []
        for row in rows:
            result = _load_result(row["result_json"]) if row["result_json"] else None
            if result is None:
                result = IPResult(ip=row["ip"], status=row["status"])
            results.append(result)
        return results

    def session_ips(self, session_id: int) -> list[str]:
        rows = self.conn.execute(
            "SELECT ip FROM session_items WHERE session_id=? ORDER BY position", (session_id,)
        ).fetchall()
        return [r["ip"] for r in rows]

    def pending_ips(self, session_id: int) -> list[str]:
        rows = self.conn.execute(
            "SELECT ip FROM session_items WHERE session_id=? AND status='pending' ORDER BY position",
            (session_id,),
        ).fetchall()
        return [r["ip"] for r in rows]

    def count_items(self, session_id: int) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM session_items WHERE session_id=?", (session_id,)
        ).fetchone()[0]

    def save_item_result(self, session_id: int, result: IPResult) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE session_items SET status=?, result_json=?, updated_at=? WHERE session_id=? AND ip=?",
                (result.status, json.dumps(result.to_dict(), ensure_ascii=False), utc_now_iso(), session_id, result.ip),
            )

    # ---------- cache ----------
    def cache_get(self, ip: str, *, max_age_days: int, verbose: bool, ttl_hours: int) -> IPResult | None:
        row = self.conn.execute(
            "SELECT fetched_at, result_json FROM cache WHERE ip=? AND max_age_days=? AND verbose>=?"
            " ORDER BY fetched_at DESC LIMIT 1",
            (ip, max_age_days, int(verbose)),
        ).fetchone()
        if row is None:
            return None
        fetched = parse_iso(row["fetched_at"])
        if fetched is None or utc_now() - fetched > timedelta(hours=ttl_hours):
            return None
        return _load_result(row["result_json"])

    def cache_put(self, result: IPResult, *, max_age_days: int, verbose: bool) -> None:
        if result.demo or result.status != CheckStatus.OK:
            return  # демо-данные и ошибки не кэшируются
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO cache(ip, max_age_days, verbose, fetched_at, result_json) VALUES (?,?,?,?,?)",
                (
                    result.ip,
                    max_age_days,
                    int(verbose),
                    result.checked_at or utc_now_iso(),
                    json.dumps(result.to_dict(), ensure_ascii=False),
                ),
            )

    def cached_ips(self, ips: list[str], *, max_age_days: int, verbose: bool, ttl_hours: int) -> list[str]:
        return [
            ip for ip in ips if self.cache_get(ip, max_age_days=max_age_days, verbose=verbose, ttl_hours=ttl_hours)
        ]

    def clear_cache(self) -> int:
        with self.conn:
            return self.conn.execute("DELETE FROM cache").rowcount

    def cache_size(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0]

    # ---------- API rate state ----------
    def get_rate_state(self) -> RateState:
        rows = dict(self.conn.execute("SELECT key, value FROM api_state").fetchall())
        state = RateState(
            limit=_opt_int(rows.get("limit")),
            remaining=_opt_int(rows.get("remaining")),
            reset_at=_opt_float(rows.get("reset_at")),
            used_today=_opt_int(rows.get("used_today")) or 0,
            day=rows.get("day"),
        )
        today = utc_now().date().isoformat()
        if state.day != today:
            state.used_today = 0
            state.day = today
            if state.reset_at is None:
                state.remaining = None  # время сброса неизвестно — вчерашний остаток устарел
        if state.reset_at is not None and state.reset_at <= utc_now().timestamp():
            state.remaining = None  # лимит уже сброшен, фактический остаток неизвестен
        return state

    def reset_rate_state(self) -> None:
        """Сброс сведений о лимите (смена или удаление API-ключа)."""
        with self.conn:
            self.conn.execute("DELETE FROM api_state")

    def save_rate_state(self, state: RateState) -> None:
        values = {
            "limit": state.limit,
            "remaining": state.remaining,
            "reset_at": state.reset_at,
            "used_today": state.used_today,
            "day": state.day,
        }
        with self.conn:
            self.conn.executemany(
                "INSERT OR REPLACE INTO api_state(key, value) VALUES (?, ?)",
                [(k, None if v is None else str(v)) for k, v in values.items()],
            )


def _load_result(raw: str) -> IPResult | None:
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict) or "ip" not in data:
        return None
    try:
        return IPResult.from_dict(data)
    except TypeError:
        return None


def _opt_int(value) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _opt_float(value) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
