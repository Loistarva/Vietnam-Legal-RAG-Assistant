"""FairSlots: first-come async wait for a pipeline/summary slot, without a worker thread."""
import asyncio
import threading

import pytest

from api.slots import FairSlots


def held(poll_seconds: float = 0.01) -> FairSlots:
    slots = FairSlots(1, poll_seconds=poll_seconds)
    assert slots.acquire(blocking=False)
    return slots


def test_waiters_take_the_slot_in_arrival_order():
    slots = held()
    order = []

    async def waiter(name):
        assert await slots.acquire_async(timeout=5)
        order.append(name)
        await asyncio.sleep(0.02)
        slots.release()

    async def main():
        tasks = []
        for name in "abc":
            tasks.append(asyncio.create_task(waiter(name)))
            await asyncio.sleep(0.03)
        assert slots.queued() == 3
        slots.release()
        await asyncio.gather(*tasks)

    asyncio.run(main())
    assert order == ["a", "b", "c"]
    assert slots.queued() == 0


def test_a_later_waiter_cannot_take_a_free_slot_ahead_of_an_older_one():
    slots = FairSlots(1, poll_seconds=0.01)
    older = object()
    slots._waiters.append(older)  # an older waiter, e.g. on another event loop
    assert asyncio.run(slots.acquire_async(timeout=0.1)) is False
    slots._waiters.remove(older)
    assert asyncio.run(slots.acquire_async(timeout=0.1)) is True
    slots.release()


def test_timeout_returns_false_and_leaves_capacity_unchanged():
    slots = held()
    assert asyncio.run(slots.acquire_async(timeout=0.05)) is False
    assert slots.queued() == 0
    slots.release()
    assert slots.acquire(blocking=False)
    assert not slots.acquire(blocking=False)
    slots.release()
    with pytest.raises(ValueError):
        slots.release()


def test_cancelled_waiter_leaves_the_queue_without_a_slot():
    slots = held()

    async def main():
        task = asyncio.create_task(slots.acquire_async())
        await asyncio.sleep(0.03)
        assert slots.queued() == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert slots.queued() == 0
        slots.release()
        assert await slots.acquire_async(timeout=0.5)

    asyncio.run(main())
    slots.release()


def test_release_from_a_worker_thread_wakes_the_waiter():
    slots = held()
    timer = threading.Timer(0.05, slots.release)
    timer.start()
    try:
        assert asyncio.run(slots.acquire_async(timeout=2)) is True
    finally:
        timer.join()
    slots.release()
