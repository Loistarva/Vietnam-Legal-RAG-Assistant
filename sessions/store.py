"""SQLite session history. Each completed turn and its summary commit together."""
from collections.abc import Sequence
from dataclasses import astuple, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sqlite3
from threading import Lock
from typing import Protocol


@dataclass(frozen=True)
class SessionRecord:
    session_id: str
    created_at: str
    last_turn_at: str
    expires_at: str
    title: str
    turn_count: int = 0
    store_version: str = "session_store_v1"


@dataclass(frozen=True)
class TurnRecord:
    session_id: str
    turn_index: int
    query_id: str
    asked_at: str
    question_masked: str
    effective_query_masked: str | None
    clarification_round: int
    clarification_root: int | None
    status: str
    response_json: str
    versions_json: str


class SessionStore(Protocol):
    def create(self, session: SessionRecord) -> None: ...
    def get(self, session_id: str, *, now: datetime) -> SessionRecord | None: ...
    def append_turn(self, turn: TurnRecord, *, now: datetime, new_session: SessionRecord | None = None) -> None: ...
    def list_summaries(self, session_ids: Sequence[str], *, now: datetime) -> list[SessionRecord]: ...
    def list_turns(self, session_id: str, *, now: datetime) -> list[TurnRecord] | None: ...
    def delete(self, session_id: str) -> bool: ...
    def purge_expired(self, *, now: datetime) -> int: ...


_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, last_turn_at TEXT NOT NULL,
    expires_at TEXT NOT NULL, title TEXT NOT NULL, turn_count INTEGER NOT NULL, store_version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS turns (
    session_id TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    turn_index INTEGER NOT NULL, query_id TEXT NOT NULL, asked_at TEXT NOT NULL,
    question_masked TEXT NOT NULL, effective_query_masked TEXT,
    clarification_round INTEGER NOT NULL DEFAULT 0, clarification_root INTEGER,
    status TEXT NOT NULL, response_json TEXT NOT NULL, versions_json TEXT NOT NULL,
    PRIMARY KEY (session_id, turn_index)
);
CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at);
"""
_INSERT_SESSION = "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?)"


class SqliteSessionStore:
    def __init__(self, path: str | Path, *, session_ttl_days: int = 30):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._ttl = timedelta(days=session_ttl_days)
        self._lock = Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def create(self, session: SessionRecord) -> None:
        with self._lock, self._db:
            self._db.execute(_INSERT_SESSION, astuple(session))

    def get(self, session_id: str, *, now: datetime) -> SessionRecord | None:
        rows = self.list_summaries([session_id], now=now)
        return rows[0] if rows else None

    def append_turn(self, turn: TurnRecord, *, now: datetime, new_session: SessionRecord | None = None) -> None:
        now = now.astimezone(UTC)
        with self._lock, self._db:
            if new_session is not None:
                self._db.execute(_INSERT_SESSION, astuple(new_session))
            changed = self._db.execute(
                "UPDATE sessions SET turn_count=?, last_turn_at=?, expires_at=? "
                "WHERE session_id=? AND turn_count=? AND expires_at>?",
                (turn.turn_index, now.isoformat(), (now + self._ttl).isoformat(),
                 turn.session_id, turn.turn_index - 1, now.isoformat()),
            )
            if not changed.rowcount:
                raise ValueError("Session expired, deleted or modified during this turn")
            self._db.execute("INSERT INTO turns VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", astuple(turn))

    def list_summaries(self, session_ids: Sequence[str], *, now: datetime) -> list[SessionRecord]:
        if not session_ids:
            return []
        placeholders = ",".join("?" for _ in session_ids)
        with self._lock:
            rows = self._db.execute(
                f"SELECT * FROM sessions WHERE expires_at>? AND session_id IN ({placeholders}) "
                "ORDER BY last_turn_at DESC, session_id", (now.astimezone(UTC).isoformat(), *session_ids),
            )
            return [SessionRecord(*row) for row in rows]

    def list_turns(self, session_id: str, *, now: datetime) -> list[TurnRecord] | None:
        with self._lock:
            rows = self._db.execute(
                "SELECT t.* FROM sessions s LEFT JOIN turns t USING(session_id) "
                "WHERE s.session_id=? AND s.expires_at>? ORDER BY t.turn_index",
                (session_id, now.astimezone(UTC).isoformat()),
            ).fetchall()
            if not rows:
                return None
            return [TurnRecord(*row) for row in rows if row[0] is not None]

    def delete(self, session_id: str) -> bool:
        with self._lock, self._db:
            return bool(self._db.execute("DELETE FROM sessions WHERE session_id=?", (session_id,)).rowcount)

    def purge_expired(self, *, now: datetime) -> int:
        with self._lock, self._db:
            return self._db.execute("DELETE FROM sessions WHERE expires_at<=?", (now.astimezone(UTC).isoformat(),)).rowcount


class InMemorySessionStore(SqliteSessionStore):
    def __init__(self, *, session_ttl_days: int = 30):
        super().__init__(":memory:", session_ttl_days=session_ttl_days)
