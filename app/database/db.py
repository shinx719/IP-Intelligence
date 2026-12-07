"""SQLite: соединение, схема и миграции.

Каждый поток открывает собственное соединение (sqlite3 не разделяет их между потоками).
Режим WAL позволяет UI читать данные, пока рабочий поток записывает результаты.
API-ключ в базе не хранится.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1

_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS sessions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT    NOT NULL,
    created_at     TEXT    NOT NULL,
    updated_at     TEXT    NOT NULL,
    max_age_days   INTEGER NOT NULL,
    verbose        INTEGER NOT NULL DEFAULT 1,
    force_refresh  INTEGER NOT NULL DEFAULT 0,
    demo           INTEGER NOT NULL DEFAULT 0,
    status         TEXT    NOT NULL DEFAULT 'new',
    message        TEXT
);

CREATE TABLE IF NOT EXISTS session_items (
    session_id  INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    position    INTEGER NOT NULL,
    ip          TEXT    NOT NULL,
    status      TEXT    NOT NULL DEFAULT 'pending',
    result_json TEXT,
    updated_at  TEXT,
    PRIMARY KEY (session_id, ip)
);
CREATE INDEX IF NOT EXISTS idx_items_session_status ON session_items(session_id, status);

CREATE TABLE IF NOT EXISTS cache (
    ip           TEXT    NOT NULL,
    max_age_days INTEGER NOT NULL,
    verbose      INTEGER NOT NULL,
    fetched_at   TEXT    NOT NULL,
    result_json  TEXT    NOT NULL,
    PRIMARY KEY (ip, max_age_days, verbose)
);

CREATE TABLE IF NOT EXISTS api_state (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA synchronous=NORMAL")
        self._migrate(conn)
        return conn

    @staticmethod
    def _migrate(conn: sqlite3.Connection) -> None:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version < 1:
            conn.executescript(_SCHEMA_V1)
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            conn.commit()
