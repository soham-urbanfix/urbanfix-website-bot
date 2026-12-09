"""Tiny in-memory rate limiter for the chat endpoint.

A simple sliding window per key (we use the session id). This protects the
model from bursts and abuse without adding a dependency. Swap for Redis-based
limiting when running multiple server instances.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Any, Callable, Mapping, Optional

from config import RATE_LIMIT_BACKEND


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


class RedisRateLimiter:
    """Fixed-window rate limiter shared across instances via Redis.

    Uses an atomic INCR per key and sets the expiry on the first hit. A fixed
    window is simple and predictable; the small burst-at-boundary trade-off is
    acceptable for chat limits.
    """

    def __init__(
        self,
        client: Any,
        max_calls: int,
        window_seconds: float,
        prefix: str = "urbanassist:rl:",
    ) -> None:
        self._client = client
        self._max_calls = int(max_calls)
        self._window = int(window_seconds)
        self._prefix = prefix

    def allow(self, key: str) -> bool:
        """Count a hit and return True while under the limit."""
        full_key = f"{self._prefix}{key}"
        current = self._client.incr(full_key)
        if current == 1:
            # Start the window on the first hit. INCR is atomic in Redis.
            self._client.expire(full_key, self._window)
        return current <= self._max_calls

    def reset(self, key: str) -> None:
        self._client.delete(f"{self._prefix}{key}")


class UpstashRateLimiter:
    """Fixed-window rate limiter using the Upstash REST API."""

    def __init__(
        self,
        client: Any,
        max_calls: int,
        window_seconds: float,
        prefix: str = "urbanassist:rl:",
    ) -> None:
        self._client = client
        self._max_calls = int(max_calls)
        self._window = int(window_seconds)
        self._prefix = prefix

    def allow(self, key: str) -> bool:
        full_key = f"{self._prefix}{key}"
        current = int(self._client.execute("INCR", full_key))
        if current == 1:
            self._client.execute("EXPIRE", full_key, self._window)
        return current <= self._max_calls

    def reset(self, key: str) -> None:
        self._client.execute("DEL", f"{self._prefix}{key}")


def build_rate_limiter(max_calls: int, window_seconds: float, namespace: str):
    """Return a memory, Redis or Upstash limiter based on ``RATE_LIMIT_BACKEND``."""
    if RATE_LIMIT_BACKEND == "upstash":
        from api.upstash_client import get_upstash_client

        return UpstashRateLimiter(
            get_upstash_client(),
            max_calls,
            window_seconds,
            prefix=f"urbanassist:rl:{namespace}:",
        )

    if RATE_LIMIT_BACKEND == "redis":
        from api.redis_client import get_redis_client

        return RedisRateLimiter(
            get_redis_client(),
            max_calls,
            window_seconds,
            prefix=f"urbanassist:rl:{namespace}:",
        )
    return RateLimiter(max_calls, window_seconds)
