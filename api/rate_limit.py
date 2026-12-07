"""Request quotas shared by the JSON and SSE ask endpoints."""
from __future__ import annotations

import hmac
import math
import os
import secrets
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from ipaddress import ip_address
from pathlib import Path
from typing import Literal, Protocol
from uuid import uuid4

import yaml
from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field, IPvAnyAddress, StrictBool

from api.dependencies import validated_ask_request
from api.errors import RateLimitExceededError
from api.settings import DEFAULT_RATE_LIMIT_CONFIG
from orchestration.ask_service import new_query_id
from orchestration.events import NullEventSink, StageEmitter
from schemas.models import AskRequest


class RateLimitRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    limit: int = Field(strict=True, gt=0)
    window_seconds: int = Field(strict=True, gt=0)


class RateLimitConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    enabled: StrictBool
    backend: Literal["memory"]
    ask_per_ip: RateLimitRule
    ask_per_session: RateLimitRule
    sessions_per_ip: RateLimitRule
    summarize_per_ip: RateLimitRule
    trusted_proxies: tuple[IPvAnyAddress, ...]


def load_rate_limit_config(path: str | Path = DEFAULT_RATE_LIMIT_CONFIG) -> RateLimitConfig:
    config = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(config, dict) or set(config) != {"rate_limit"}:
        raise ValueError("Expected a single rate_limit section")
    section = config["rate_limit"]
    if isinstance(section, dict) and "trusted_proxies" in section:
        proxies = section["trusted_proxies"]
        if not isinstance(proxies, list) or not all(isinstance(ip, str) for ip in proxies):
            raise ValueError("trusted_proxies must be a list of IP addresses")
    return RateLimitConfig.model_validate(section)


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    scope: str | None = None
    retry_after_seconds: int = 0


class RateLimitBackend(Protocol):
    def check_and_hit(self, keys: Sequence[tuple[str, int, int]], *, now: float) -> RateLimitDecision: ...


@dataclass
class _Window:
    start: int
    seconds: int
    previous: int = 0
    current: int = 0


def _first_accepted_wait(now: float, window: _Window, limit: int) -> int:
    """Smallest whole-second wait after which the estimate is strictly below the limit.

    Assumes no further hits and simulates the rollover: once the current window ends,
    its count becomes the weighted previous window of the next one.
    """
    seconds = window.seconds
    end = window.start + seconds
    for wait in range(1, 2 * seconds + 2):
        moment = now + wait
        if moment < end:
            estimate = window.current + window.previous * (1 - (moment - window.start) / seconds)
        elif moment < end + seconds:
            estimate = window.current * (1 - (moment - end) / seconds)
        else:
            estimate = 0.0
        if estimate < limit:
            return wait
    return 2 * seconds + 1


class MemoryRateLimitBackend:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._windows: dict[str, _Window] = {}
        self._calls = 0
        self._last_time = -math.inf

    def check_and_hit(self, keys: Sequence[tuple[str, int, int]], *, now: float) -> RateLimitDecision:
        with self._lock:
            # Concurrent callers can acquire the lock in a different order from their timestamps.
            now = self._last_time = max(now, self._last_time)
            self._calls += 1
            if self._calls % 1000 == 0:
                self._windows = {k: v for k, v in self._windows.items() if now < v.start + 2 * v.seconds}
            pending = []
            decision = RateLimitDecision(True)
            for key, limit, seconds in keys:
                start = math.floor(now / seconds) * seconds
                window = self._windows.get(key)
                if window is None or window.start != start:
                    previous = window.current if window and window.start == start - seconds else 0
                    window = _Window(start, seconds, previous)
                elapsed = now - start
                if window.current + window.previous * (1 - elapsed / seconds) >= limit:
                    retry = _first_accepted_wait(now, window, limit)
                    if retry > decision.retry_after_seconds:
                        decision = RateLimitDecision(False, key.partition(":")[0], retry)
                pending.append((key, window))
            if decision.allowed:
                for key, window in pending:
                    window.current += 1
                    self._windows[key] = window
            return decision


class RateLimiter:
    def __init__(self, config: RateLimitConfig, backend: RateLimitBackend | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.config = config
        self.backend = backend if backend is not None else MemoryRateLimitBackend()
        self.clock = clock
        raw_key = os.environ.get("LEGAL_RAG_SESSION_HASH_KEY", "")
        if raw_key and len(raw_key) < 32:
            raise ValueError("LEGAL_RAG_SESSION_HASH_KEY requires at least 32 characters")
        self._secret = raw_key.encode() if raw_key else secrets.token_bytes(32)
        self._log_lock = threading.Lock()
        self._next_warning = -math.inf

    def _client(self, request: Request) -> str:
        peer = request.client.host if request.client else "unknown"
        try:
            address = ip_address(peer)
        except ValueError:
            return peer
        if address not in self.config.trusted_proxies:
            return str(address)
        for entry in reversed(request.headers.get("X-Forwarded-For", "").split(",")):
            hop = entry.strip()
            if not hop:
                continue
            try:
                hop_addr = ip_address(hop)
            except ValueError:
                return str(address)
            if hop_addr not in self.config.trusted_proxies:
                return str(hop_addr)
        return str(address)

    def _hash(self, value: str) -> str:
        return hmac.digest(self._secret, value.encode("utf-8"), "sha256").hex()

    def enforce(self, request: Request, *, ask: bool, session_id: str | None = None) -> None:
        rule = self.config.ask_per_ip if ask else self.config.sessions_per_ip
        self._enforce(request, "ask" if ask else "sessions", rule, session_id)

    def enforce_summarize(self, request: Request) -> None:
        self._enforce(request, "summarize", self.config.summarize_per_ip)

    def _enforce(self, request: Request, group: str, rule: RateLimitRule, session_id: str | None = None) -> None:
        if not self.config.enabled:
            return
        client_hash = self._hash(self._client(request))
        keys = [(f"ip:{group}:{client_hash}", rule.limit, rule.window_seconds)]
        if session_id:
            rule = self.config.ask_per_session
            keys.append((f"session:{self._hash(session_id)}", rule.limit, rule.window_seconds))
        try:
            decision = self.backend.check_and_hit(keys, now=self.clock())
            if decision.allowed:
                return
        except (ConnectionError, TimeoutError):
            with self._log_lock:
                now = self.clock()
                if now < self._next_warning:
                    return
                self._next_warning = now + 60
            self._events(request).emit("api", "rate_limit_backend_unavailable", "error")
            return
        scope, retry = decision.scope, decision.retry_after_seconds
        if scope is None:
            raise RuntimeError("RateLimitBackend returned allowed=False without scope")
        self._events(request).emit("api", "rate_limited", "rejected", error_code="RATE_LIMITED",
                                   rate_limit_scope=scope, retry_after_seconds=retry, client_hash=client_hash,
                                   http_status=429)
        raise RateLimitExceededError(scope, retry)

    @staticmethod
    def _events(request: Request) -> StageEmitter:
        if not getattr(request.state, "query_id", None):
            request.state.query_id = new_query_id()
        service = getattr(request.app.state, "ask_service", None)
        sink = getattr(service, "sink", None) or NullEventSink()
        return StageEmitter(request.state.query_id, sink)


def enforce_ask_rate_limit(request: Request, body: AskRequest = Depends(validated_ask_request)) -> None:
    request.app.state.rate_limiter.enforce(request, ask=True, session_id=body.session_id)


def enforce_session_rate_limit(request: Request) -> None:
    request.app.state.rate_limiter.enforce(request, ask=False)


def enforce_summarize_rate_limit(request: Request) -> None:
    if not getattr(request.state, "query_id", None):
        request.state.query_id = "sum_" + uuid4().hex
    request.app.state.rate_limiter.enforce_summarize(request)
