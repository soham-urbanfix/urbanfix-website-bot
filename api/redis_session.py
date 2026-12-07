"""Redis-backed storage for serializable session state.

This stores only a JSON state blob per session (history, in-progress collector,
metrics), never live objects. Redis provides the shared, expiring storage that
lets multiple API instances serve the same conversation.

Key layout:
    urbanassist:sess:{session_id}   -> JSON state, with an idle TTL
    urbanassist:lock:{session_id}   -> short-lived lock while a turn is handled
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Callable, Optional


class RedisSessionStore:
    """Minimal wrapper over a Redis client for session state + per-session lock."""

    def __init__(
        self,
        client: Any,
        idle_ttl: int,
        max_ttl: int,
        prefix: str = "urbanassist:sess:",
        lock_ttl_ms: int = 15000,
        now_func: Callable[[], float] = time.time,
    ) -> None:
        self._client = client
        self._idle_ttl = int(idle_ttl)
        self._max_ttl = int(max_ttl)
        self._prefix = prefix
        self._lock_ttl_ms = int(lock_ttl_ms)
        self._now = now_func

    def _key(self, session_id: str) -> str:
        return f"{self._prefix}{session_id}"

    def _lock_key(self, session_id: str) -> str:
        return f"urbanassist:lock:{session_id}"

    # ------------------------------------------------------------------
    # Session state
    # ------------------------------------------------------------------
    def load(self, session_id: str) -> Optional[dict]:
        """Load state, enforcing the absolute max lifetime in code.

        Redis only holds one TTL (we set it to the idle TTL on save), so the
        absolute cap is checked here against the stored ``created_at``.
        """
        raw = self._client.get(self._key(session_id))
        if raw is None:
            return None
        try:
            state = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            self.delete(session_id)
            return None

        created_at = float(state.get("created_at", self._now()))
        if self._now() - created_at > self._max_ttl:
            self.delete(session_id)
            return None
        return state

    def save(self, session_id: str, state: dict) -> None:
        """Persist state and refresh the idle TTL."""
        self._client.set(self._key(session_id), json.dumps(state), ex=self._idle_ttl)

    def delete(self, session_id: str) -> None:
        self._client.delete(self._key(session_id))

    def active_count(self) -> int:
        """Approximate number of live sessions (SCAN over the prefix)."""
        return sum(1 for _ in self._client.scan_iter(match=f"{self._prefix}*"))

    # ------------------------------------------------------------------
    # Per-session lock (prevents two turns interleaving on one conversation)
    # ------------------------------------------------------------------
    def acquire_lock(self, session_id: str) -> Optional[str]:
        """Try to take the session lock. Returns a token, or None if busy."""
        token = uuid.uuid4().hex
        acquired = self._client.set(
            self._lock_key(session_id), token, nx=True, px=self._lock_ttl_ms
        )
        return token if acquired else None

    def release_lock(self, session_id: str, token: str) -> None:
        """Release the lock only if we still own it (best effort)."""
        if self._client.get(self._lock_key(session_id)) == token:
            self._client.delete(self._lock_key(session_id))
