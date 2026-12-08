"""Cancellation shared by the review worker and its asynchronous model calls."""
import asyncio
from contextvars import ContextVar


review_stop_signal = ContextVar('review_stop_signal', default=None)


class ReviewStopped(Exception):
    pass


def check_review_stop():
    signal = review_stop_signal.get()
    if signal is not None and signal.is_set():
        raise ReviewStopped()


async def interruptible_review(operation):
    signal = review_stop_signal.get()
    if signal is None:
        return await operation()
    check_review_stop()
    task = asyncio.create_task(operation())
    try:
        while not signal.is_set():
            if (await asyncio.wait({task}, timeout=0.15))[0]:
                check_review_stop()
                return task.result()
        raise ReviewStopped()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
