"""Limits how often one address may call the public endpoints.

Counts are kept in memory, which is enough for one API process. With several of them, the
counts would have to move to a shared store.
"""

import time
from collections import deque
from collections.abc import Callable
from math import ceil

from fastapi import Request

from app.errors import AppError

_WINDOW_SECONDS = 60.0
_MOST_ADDRESSES = 10_000
_calls: dict[tuple[str, str], deque[float]] = {}


def reset() -> None:
    _calls.clear()


def at_most(calls: int, name: str) -> Callable[[Request], None]:
    """A FastAPI dependency: this many calls a minute for each address."""

    def check(request: Request) -> None:
        now = time.monotonic()
        # Behind the proxy, uvicorn replaces this with the visitor's address.
        key = (name, request.client.host if request.client else "unknown")
        if key not in _calls and len(_calls) >= _MOST_ADDRESSES:
            _forget_old(now)
        recent = _calls.setdefault(key, deque())
        while recent and recent[0] <= now - _WINDOW_SECONDS:
            recent.popleft()
        if len(recent) >= calls:
            wait = ceil(recent[0] + _WINDOW_SECONDS - now)
            raise AppError(429, "too_many_requests", f"Too many requests. Try again in {wait} seconds.")
        recent.append(now)

    return check


def _forget_old(now: float) -> None:
    for key in [k for k, times in _calls.items() if not times or times[-1] <= now - _WINDOW_SECONDS]:
        del _calls[key]
