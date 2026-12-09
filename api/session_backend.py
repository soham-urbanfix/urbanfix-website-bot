"""Session backends for the API.

``build_backend`` selects, from configuration, whether sessions live in process
memory (single instance) or in Redis (shared across instances). Both expose the
same tiny interface so ``api/app.py`` does not care which one is used:

    handle(session_id, message) -> (session_id, reply)
    metrics(session_id) -> dict | None
    reset(session_id) -> None
    active_count() -> int
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Optional

from api.redis_client import get_redis_client
from api.redis_session import RedisSessionStore
from api.session_store import SessionStore
from api.upstash_session import UpstashSessionStore
from config import (
    REDIS_PREFIX,
    SESSION_BACKEND,
    SESSION_IDLE_TTL_SECONDS,
    SESSION_MAX_TTL_SECONDS,
)


class SessionBusyError(RuntimeError):
    """Raised when another request is already handling this session."""


class InMemoryBackend:
    """Single-process backend that keeps a live bot per session."""

    def __init__(self, bot_factory: Any, idle_ttl: int, max_ttl: int) -> None:
        self._store = SessionStore(
            factory=bot_factory, idle_ttl=idle_ttl, max_ttl=max_ttl
        )

    def handle(self, session_id: str, message: str) -> tuple[str, str]:
        session_id, entry = self._store.get_or_create(session_id)
        with entry.lock:
            reply = entry.value.handle(message)
        return session_id, reply

    def metrics(self, session_id: str) -> Optional[dict]:
        entry = self._store.get(session_id)
        return entry.value.metrics.summary() if entry else None

    def reset(self, session_id: str) -> None:
        self._store.reset(session_id)

    def active_count(self) -> int:
        return self._store.active_count()


class RedisBackend:
    """Shared backend: load state -> rebuild bot -> handle -> save state."""

    def __init__(self, bot_factory: Any, store: RedisSessionStore) -> None:
        self._factory = bot_factory
        self._store = store

    def handle(self, session_id: str, message: str) -> tuple[str, str]:
        session_id = session_id or uuid.uuid4().hex
        token = self._store.acquire_lock(session_id)
        if token is None:
            raise SessionBusyError(session_id)

        try:
            state = self._store.load(session_id)
            now = time.time()
            if state is None:
                state = {
                    "session_id": session_id,
                    "created_at": now,
                    "history": [],
                    "collector": None,
                    "pending_query": "",
                    "metrics": {},
                }

            bot = self._factory.from_state(state)
            reply = bot.handle(message)

            new_state = bot.to_state()
            new_state["session_id"] = session_id
            # Preserve the original creation time so the absolute TTL holds.
            new_state["created_at"] = state.get("created_at", now)
            self._store.save(session_id, new_state)
            return session_id, reply
        finally:
            self._store.release_lock(session_id, token)

    def metrics(self, session_id: str) -> Optional[dict]:
        state = self._store.load(session_id)
        if state is None:
            return None
        from metrics import Metrics

        return Metrics.from_counts(state.get("metrics", {})).summary()

    def reset(self, session_id: str) -> None:
        self._store.delete(session_id)

    def active_count(self) -> int:
        return self._store.active_count()


def build_backend(bot_factory: Any):
    """Create the configured backend. Import of the redis package is lazy so
    the memory backend works even if the redis package is not installed."""
    if SESSION_BACKEND == "upstash":
        from api.upstash_client import get_upstash_client

        store = UpstashSessionStore(
            get_upstash_client(),
            idle_ttl=SESSION_IDLE_TTL_SECONDS,
            max_ttl=SESSION_MAX_TTL_SECONDS,
            prefix=REDIS_PREFIX,
        )
        return RedisBackend(bot_factory, store)

    if SESSION_BACKEND == "redis":
        store = RedisSessionStore(
            get_redis_client(),
            idle_ttl=SESSION_IDLE_TTL_SECONDS,
            max_ttl=SESSION_MAX_TTL_SECONDS,
            prefix=REDIS_PREFIX,
        )
        return RedisBackend(bot_factory, store)

    return InMemoryBackend(
        bot_factory,
        idle_ttl=SESSION_IDLE_TTL_SECONDS,
        max_ttl=SESSION_MAX_TTL_SECONDS,
    )
