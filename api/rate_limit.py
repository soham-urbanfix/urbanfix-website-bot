"""Tiny in-memory rate limiter for the chat endpoint.

A simple sliding window per key (we use the session id). This protects the
model from bursts and abuse without adding a dependency. Swap for Redis-based
limiting when running multiple server instances.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Callable, Mapping, Optional


def client_ip_from(headers: Mapping[str, str], client_host: Optional[str]) -> str:
    """Best-effort real client IP, honouring common proxy headers.

    Behind an ALB / App Runner / reverse proxy, ``request.client.host`` is the
    proxy, so we prefer ``X-Forwarded-For`` (first hop) and then ``X-Real-IP``.
    Header lookups are lowercase because Starlette headers are case-insensitive
    while plain test dicts use lowercase keys.
    """
    forwarded = headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    real = headers.get("x-real-ip")
    if real:
        return real.strip()
    return client_host or "unknown"


class RateLimiter:
    """Allow at most ``max_calls`` per ``window_seconds`` for each key."""

    def __init__(
        self,
        max_calls: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_calls = max_calls
        self._window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Record a hit and return True if the key is still under the limit."""
        now = self._clock()
        with self._lock:
            hits = self._hits[key]
            # Drop timestamps that fell outside the window.
            while hits and now - hits[0] >= self._window:
                hits.popleft()
            if len(hits) >= self._max_calls:
                return False
            hits.append(now)
            return True

    def reset(self, key: str) -> None:
        """Clear a key's history (e.g. when its session is reset)."""
        with self._lock:
            self._hits.pop(key, None)
