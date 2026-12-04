"""Purge expired conversation history and expired JSONL event logs."""
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sessions.config import DEFAULT_DB, load_session_config
from sessions.store import SqliteSessionStore


def event_log_files(event_log: Path) -> list[Path]:
    """The configured log file and its dated rotations ``<stem>.<YYYY-MM-DD>[.N]<suffix>``.

    Other files in the folder (benchmark JSONL, ``<stem>_backup.jsonl``) are never touched, and a
    directory is not a log file, so it yields nothing."""
    if event_log.is_dir() or not event_log.parent.is_dir():
        return []
    stem, suffix = map(re.escape, (event_log.stem, event_log.suffix))
    rotated = re.compile(rf"{stem}\.\d{{4}}-\d{{2}}-\d{{2}}(?:\.\d+)?{suffix}")
    return [event_log, *(path for path in event_log.parent.iterdir() if rotated.fullmatch(path.name))]


def purge(db: Path, event_log: Path | None, *, now: datetime, retention_days: int) -> tuple[int, int]:
    sessions_removed = logs_removed = 0
    if db.is_file():
        store = SqliteSessionStore(db)
        try:
            sessions_removed = store.purge_expired(now=now)
        finally:
            store.close()
    if event_log:
        paths = event_log_files(event_log)
        cutoff = (now - timedelta(days=retention_days)).timestamp()
        for path in paths:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                logs_removed += 1
    return sessions_removed, logs_removed


def main() -> None:
    config = load_session_config()
    event_log = os.environ.get("LEGAL_RAG_EVENT_LOG")
    sessions, logs = purge(Path(os.environ.get("LEGAL_RAG_SESSION_DB") or DEFAULT_DB),
                           Path(event_log) if event_log else None, now=datetime.now(UTC),
                           retention_days=config.log_retention_days)
    print(f"Removed {sessions} expired sessions and {logs} expired log files.")


if __name__ == "__main__":
    main()
