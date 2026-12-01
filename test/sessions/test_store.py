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
    for filename, age in [("events.jsonl", 29), ("events.2026-10-01.jsonl", 31), ("other.jsonl", 31), ("old.txt", 31)]:
        path = tmp_path / filename
        path.touch()
        timestamp = (now - timedelta(days=age)).timestamp()
        os.utime(path, (timestamp, timestamp))
    assert purge(db, tmp_path / "events.jsonl", now=now, retention_days=30) == (1, 1)
    assert all((tmp_path / name).is_file() for name in ["events.jsonl", "other.jsonl", "old.txt"])
    assert not (tmp_path / "events.2026-10-01.jsonl").exists()
    with sqlite3.connect(db) as connection:
        assert connection.execute("SELECT session_id FROM turns").fetchall() == [(recent,), (recent,)]
