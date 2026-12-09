"""Upstash REST-backed session state.

Implements the same interface as RedisSessionStore (load/save/delete/
active_count/acquire_lock/release_lock) so it can be used with RedisBackend.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Callable, Optional


class UpstashSessionStore:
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

    def load(self, session_id: str) -> Optional[dict]:
        raw = self._client.execute("GET", self._key(session_id))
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
        self._client.execute(
            "SET", self._key(session_id), json.dumps(state), "EX", self._idle_ttl
        )

    def delete(self, session_id: str) -> None:
        self._client.execute("DEL", self._key(session_id))

    def active_count(self) -> int:
        # Counting keys would require KEYS/SCAN, which is costly on Upstash.
        return 0

    def acquire_lock(self, session_id: str) -> Optional[str]:
        token = uuid.uuid4().hex
        result = self._client.execute(
            "SET", self._lock_key(session_id), token, "NX", "PX", self._lock_ttl_ms
        )
        return token if result == "OK" else None

    def release_lock(self, session_id: str, token: str) -> None:
        if self._client.execute("GET", self._lock_key(session_id)) == token:
            self._client.execute("DEL", self._lock_key(session_id))
