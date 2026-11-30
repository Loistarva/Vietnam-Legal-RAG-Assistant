import os
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Literal, Protocol

import yaml
from pydantic import BaseModel, ConfigDict, Field

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "cache.yaml"


class CacheBackend(Protocol):
    def get(self, key: str) -> bytes | None: ...
    def set(self, key: str, value: bytes, ttl_seconds: int) -> None: ...
    def delete_prefix(self, prefix: str) -> None: ...
    def clear(self) -> None: ...
    def stats(self) -> dict[str, int]: ...


class MemoryCacheBackend:
    def __init__(self, max_entries: int = 2000, *, clock: Callable[[], float] = monotonic):
        if max_entries < 1:
            raise ValueError("max_entries must be positive")
        self.max_entries = max_entries
        self._clock = clock
        self._entries: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
        self._lock = Lock()
        self._hits = self._misses = 0

    def get(self, key: str) -> bytes | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and entry[0] > self._clock():
                self._entries.move_to_end(key)
                self._hits += 1
                return entry[1]
            self._entries.pop(key, None)
            self._misses += 1
            return None

    def set(self, key: str, value: bytes, ttl_seconds: int) -> None:
        with self._lock:
            now = self._clock()
            if key not in self._entries and len(self._entries) == self.max_entries:
                self._purge_expired(now)
            self._entries[key] = (now + ttl_seconds, value)
            self._entries.move_to_end(key)
            if len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)

    def _purge_expired(self, now: float) -> None:
        expired = [key for key, (expiry, _) in self._entries.items() if expiry <= now]
        for key in expired:
            del self._entries[key]

    def delete_prefix(self, prefix: str) -> None:
        with self._lock:
            for key in list(self._entries):
                if key.startswith(prefix):
                    del self._entries[key]

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def stats(self) -> dict[str, int]:
        with self._lock:
            self._purge_expired(self._clock())
            return {"entries": len(self._entries), "hits": self._hits, "misses": self._misses}


class LayerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = True


class CacheConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    backend: Literal["memory"] = "memory"
    max_entries: int = Field(default=2000, gt=0)
    ttl_seconds: int = Field(default=86400, gt=0)
    answer: LayerConfig = Field(default_factory=LayerConfig)
    retrieval: LayerConfig = Field(default_factory=LayerConfig)
    prompt: LayerConfig = Field(default_factory=LayerConfig)


LAYER_FLAGS = ("answer_cache_enabled", "retrieval_cache_enabled", "prompt_cache_enabled")


def check_official_cache():
    switch = os.environ.get("LEGAL_RAG_CACHE", "").strip()
    path = os.environ.get("LEGAL_RAG_CACHE_CONFIG")
    if switch == "off" or (not switch and not path):
        return
    if switch not in ("on", ""):
        raise ValueError("LEGAL_RAG_CACHE must be on or off")
    config = load_cache_config(path or DEFAULT_CONFIG)
    for layer in ("answer", "retrieval", "prompt"):
        if getattr(config, layer).enabled:
            raise ValueError(f"{layer}_cache_enabled must be false for official runs")


def load_cache_config(path: str | Path = DEFAULT_CONFIG) -> CacheConfig:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError("Invalid cache configuration YAML") from exc
    return CacheConfig.model_validate(data)
