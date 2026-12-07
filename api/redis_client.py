"""Shared, lazily-created Redis client.

Both the session store and the rate limiters use this so they share one
connection pool. The redis package is imported only when a Redis backend is
actually selected, so the default memory backend needs no Redis at all.
"""

from __future__ import annotations

from typing import Any, Optional

_client: Optional[Any] = None


def get_redis_client() -> Any:
    """Return a process-wide Redis client, creating it on first use."""
    global _client
    if _client is None:
        import redis  # imported only when Redis is used

        from config import REDIS_URL

        _client = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    return _client
