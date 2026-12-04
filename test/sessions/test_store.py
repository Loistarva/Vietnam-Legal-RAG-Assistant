import os
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from scripts.purge_expired import purge
from sessions.hashing import generate_session_id
from sessions.store import SessionRecord, SqliteSessionStore, TurnRecord


@pytest.mark.req("FR7.2-AC3")
@pytest.mark.req("FR7.4-AC1")
@pytest.mark.req("FR7.5-AC1")
@pytest.mark.req("NFR7.1-AC1")
def test_ttl_lookup_cascade_and_log_retention(tmp_path):
    now = datetime(2026, 12, 1, tzinfo=UTC)
    db = tmp_path / "history.sqlite3"
    old, recent, newer, unknown = (generate_session_id() for _ in range(4))
    store = SqliteSessionStore(db)
    for sid, age in [(old, 31), (recent, 2), (newer, 1)]:
        instant = now - timedelta(days=age)
        timestamp = instant.isoformat()
        session = SessionRecord(sid, timestamp, timestamp, (instant + timedelta(days=30)).isoformat(), "title")
        turn = TurnRecord(sid, 1, "first-query", timestamp, "first", None, 0, None, "SUCCESS", "{}", "{}")
        store.append_turn(turn, now=instant, new_session=session)
    assert store.get(old, now=now) is store.list_turns(old, now=now) is None
    assert [r.session_id for r in store.list_summaries([unknown, recent, old, newer], now=now)] == [newer, recent]
    store.append_turn(TurnRecord(recent, 2, "second-query", now.isoformat(), "next", None, 0, None,
                                 "SUCCESS", "{}", "{}"), now=now)
    record = store.get(recent, now=now)
    assert record.turn_count == 2 and record.last_turn_at == now.isoformat()
    assert record.expires_at == (now + timedelta(days=30)).isoformat()
    assert store.delete(newer)
    store.close()
    kept = ["events.jsonl", "other.jsonl", "benchmark.jsonl", "events_backup.jsonl", "events.old.jsonl", "old.txt"]
    for filename in [*kept, "events.2026-10-01.jsonl", "events.2026-10-02.1.jsonl"]:
        path = tmp_path / filename
        path.touch()
        timestamp = (now - timedelta(days=29 if filename == "events.jsonl" else 31)).timestamp()
        os.utime(path, (timestamp, timestamp))
    # A directory is not a log file: nothing in it is removed.
    assert purge(tmp_path / "missing.sqlite3", tmp_path, now=now, retention_days=30) == (0, 0)
    assert purge(db, tmp_path / "events.jsonl", now=now, retention_days=30) == (1, 2)
    assert all((tmp_path / name).is_file() for name in kept)
    assert not any((tmp_path / name).exists() for name in ["events.2026-10-01.jsonl", "events.2026-10-02.1.jsonl"])
    stale_log = tmp_path / "events.jsonl"
    timestamp = (now - timedelta(days=31)).timestamp()
    os.utime(stale_log, (timestamp, timestamp))
    assert purge(tmp_path / "missing.sqlite3", stale_log, now=now, retention_days=30) == (0, 1)
    assert not stale_log.exists() and all((tmp_path / name).is_file() for name in kept[1:])
    with sqlite3.connect(db) as connection:
        assert connection.execute("SELECT session_id FROM turns").fetchall() == [(recent,), (recent,)]


@pytest.mark.req("NFR7.1")
def test_default_session_db_does_not_depend_on_working_directory(tmp_path, monkeypatch):
    from pathlib import Path

    from sessions.config import DEFAULT_DB

    monkeypatch.chdir(tmp_path)
    root = Path(__file__).resolve().parents[2]
    assert DEFAULT_DB.is_absolute()
    assert DEFAULT_DB == root / "data" / "runtime" / "sessions.sqlite3"
