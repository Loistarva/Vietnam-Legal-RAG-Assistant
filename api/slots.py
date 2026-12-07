"""Request slots that queue in the event loop, first come first served, instead of in worker threads.

A request that waits in ``threading.BoundedSemaphore.acquire`` inside a worker thread keeps that
thread for the whole wait. Starlette runs every sync route and dependency on one shared pool
(40 threads), so enough queued requests stall all of them, ``/api/v1/health`` included.
``FairSlots.acquire_async`` waits in the coroutine instead, and only the oldest waiter may take a
free slot, which keeps the first-come order of the blocking semaphore.
"""
from __future__ import annotations

import asyncio
import threading
import time
from collections import deque

POLL_SECONDS = 0.05


class FairSlots(threading.BoundedSemaphore):
    """A ``threading.BoundedSemaphore`` with a first-come async wait; ``release`` is unchanged."""

    def __init__(self, value: int = 1, *, poll_seconds: float = POLL_SECONDS):
        super().__init__(value)
        self.poll_seconds = poll_seconds
        self._queue_lock = threading.Lock()
        self._waiters: deque[object] = deque()

    async def acquire_async(self, timeout: float | None = None) -> bool:
        """Take a slot and return True, or return False once ``timeout`` seconds pass first.

        A cancelled wait (client gone, shutdown) leaves the queue without taking a slot. The caller
        releases with ``release()`` when its work ends, from any thread.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        ticket: object | None = object()
        with self._queue_lock:
            self._waiters.append(ticket)
        try:
            while True:
                with self._queue_lock:
                    if self._waiters[0] is ticket and self.acquire(blocking=False):
                        self._waiters.popleft()
                        ticket = None
                        return True
                wait = self.poll_seconds
                if deadline is not None:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        return False
                    wait = min(wait, left)
                await asyncio.sleep(wait)
        finally:
            if ticket is not None:
                with self._queue_lock:
                    self._waiters.remove(ticket)

    def queued(self) -> int:
        """Number of requests waiting in ``acquire_async``."""
        with self._queue_lock:
            return len(self._waiters)


__all__ = ["POLL_SECONDS", "FairSlots"]
