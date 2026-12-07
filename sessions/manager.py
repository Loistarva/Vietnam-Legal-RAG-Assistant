"""Persist only the gated display and masked user inputs."""
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from monitoring.pii_masker import PIIMasker
from orchestration.events import StageEmitter
from schemas.models import (
    AskRequest,
    SessionLookupResponse,
    SessionSummary,
    SessionTurn,
    SessionTurnsResponse,
    SessionTurnVersions,
)
from sessions.config import SessionConfig
from sessions.hashing import generate_session_id, session_hash
from sessions.store import SessionRecord, SessionStore, TurnRecord

if TYPE_CHECKING:
    from orchestration.ask_service import AskOutcome

VERSION_FIELDS = ("prompt_version", "corpus_version", "retrieval_config_version", "threshold_config_version", "model")
DISPLAY_FIELDS = {"status", "route", "answer", "clarification", "abstention_message", "error", "error_code",
                  "citations", "evidence", "as_of_date", "as_of_date_source", "grounding_status", "disclaimer"}


@dataclass(frozen=True)
class PendingClarification:
    base_query: str
    round: int
    root: int
    as_of_date: str
    as_of_date_source: str


@dataclass
class SessionContext:
    session_id: str
    session_hash: str
    asked_at: datetime
    max_clarification_rounds: int
    max_query_chars: int
    next_index: int = 1
    pending: PendingClarification | None = None
    failure: str | None = None


class SessionManager:
    def __init__(self, store: SessionStore, key: bytes, config: SessionConfig | None = None,
                 *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.store = store
        self.config = config or SessionConfig()
        self.clock = clock
        self._key = key
        self._masker = PIIMasker()

    def hash_session_id(self, session_id: str) -> str:
        return session_hash(session_id, self._key)

    def begin_turn(self, session_id: str | None, *, max_query_chars: int = 2000,
                   new_session_id: str | None = None) -> SessionContext:
        sid = session_id or new_session_id or generate_session_id()
        ctx = SessionContext(sid, self.hash_session_id(sid), self.clock().astimezone(UTC),
                             self.config.max_clarification_rounds, max_query_chars)
        if session_id is None:
            return ctx
        try:
            turns = self.store.list_turns(sid, now=ctx.asked_at)
            if not turns:
                ctx.failure = "session_unknown"
                return ctx
            previous = turns[-1]
            ctx.next_index = previous.turn_index + 1
            if previous.status == "NEEDS_CLARIFICATION" and previous.clarification_round >= 1:
                display = json.loads(previous.response_json)
                ctx.pending = PendingClarification(previous.effective_query_masked or previous.question_masked,
                                                   previous.clarification_round, previous.clarification_root,
                                                   display["as_of_date"], display["as_of_date_source"])
        except Exception:
            ctx.failure = "store_failed"
        return ctx

    def _mask(self, text: str) -> str:
        masked = self._masker.mask_text(text)
        for label in ("EMAIL", "PHONE", "ID"):
            masked = masked.replace(f"[{label}]", f"[REDACTED_{label}]")
        return masked

    def record_turn(self, ctx: SessionContext, request: AskRequest, outcome: "AskOutcome", events: StageEmitter) -> None:
        # null tells the client to drop its id, so only an unknown session gets it; a store fault keeps
        # the id the client sent (none on a first turn, whose session was never created) (FR7.2-AC4/AC5).
        response = outcome.response
        response.session_id = None
        if ctx.failure:
            events.emit("session", ctx.failure, "error")
            if ctx.failure == "store_failed":
                response.session_id = request.session_id
            return
        try:
            now = self.clock().astimezone(UTC)
            question = self._mask(request.query)
            display = response.model_dump(mode="json", include=DISPLAY_FIELDS)
            for field in ("answer", "clarification", "abstention_message"):
                if display[field]:
                    display[field] = self._mask(display[field])
            if display["error"]:
                display["error"]["message"] = self._mask(display["error"]["message"])
            versions = {field: (outcome.versions or {}).get(field) for field in VERSION_FIELDS}
            turn = TurnRecord(ctx.session_id, ctx.next_index, response.query_id, ctx.asked_at.isoformat(), question,
                              self._mask(outcome.effective_query) if outcome.effective_query else None,
                              outcome.clarification_round, outcome.clarification_root, response.status,
                              json.dumps(display, ensure_ascii=False), json.dumps(versions, ensure_ascii=False))
            session = None
            if ctx.next_index == 1:
                limit = self.config.title_max_chars
                title = question[:limit] + "…" if len(question) > limit else question
                expires = now + timedelta(days=self.config.session_ttl_days)
                session = SessionRecord(ctx.session_id, ctx.asked_at.isoformat(), now.isoformat(), expires.isoformat(), title)
            self.store.append_turn(turn, now=now, new_session=session)
        except Exception:
            events.emit("session", "store_failed", "error")
            response.session_id = request.session_id
            return
        response.session_id = ctx.session_id
        if session:
            events.emit("session", "session_created", "ok")
        events.emit("session", "turn_recorded", "ok", turn_index=ctx.next_index,
                    clarification_round=turn.clarification_round)

    def lookup(self, ids: Sequence[str]) -> SessionLookupResponse:
        records = self.store.list_summaries(ids, now=self.clock())
        return SessionLookupResponse(sessions=[SessionSummary.model_validate(row, from_attributes=True) for row in records])

    def turns(self, session_id: str) -> SessionTurnsResponse | None:
        now = self.clock()
        record = self.store.get(session_id, now=now)
        if record is None:
            return None
        rows = self.store.list_turns(session_id, now=now)
        if rows is None:
            return None
        return SessionTurnsResponse(session_id=session_id, title=record.title, turns=[
            SessionTurn(turn_index=row.turn_index, query_id=row.query_id, asked_at=row.asked_at,
                        question=row.question_masked, display=json.loads(row.response_json),
                        clarification_round=row.clarification_round,
                        versions=SessionTurnVersions(**json.loads(row.versions_json))) for row in rows])

    def delete(self, session_id: str) -> bool:
        return self.store.delete(session_id)

    def purge_expired(self) -> int:
        return self.store.purge_expired(now=self.clock())
