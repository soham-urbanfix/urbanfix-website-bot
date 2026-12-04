"""Per-visitor session memory with idle + absolute expiry.

The bot is stateful (it keeps recent turns and any in-progress lead collection),
so a web server needs one bot instance per conversation. This store creates and
holds those instances, keyed by a session id, and drops them once they are idle
or too old. That gives "session memory" that vaporises on expiry, as agreed.

The store is generic: it is given a `factory` that builds whatever value it
should hold (the real app passes `UrbanAssistBot`). Tests pass a fake factory,
so this file and its tests never touch the model or the network.

Storage is in-process for now. The interface is deliberately small so it can be
swapped for Redis later without changing the API layer.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Optional


@dataclass
class SessionEntry:
    """One live session: its value (a bot), timestamps and a per-session lock.

    The lock serialises turns for the same session so two concurrent requests
    cannot interleave on the same bot instance.
    """

    value: Any
    created_at: float
    last_used_at: float
    lock: threading.Lock = field(default_factory=threading.Lock)


class SessionStore:
    """Thread-safe in-memory session store with TTL expiry."""

    def __init__(
        self,
        factory: Callable[[], Any],
        idle_ttl: float,
        max_ttl: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._factory = factory
        self._idle_ttl = idle_ttl
        self._max_ttl = max_ttl
        self._clock = clock
        self._sessions: dict[str, SessionEntry] = {}
        self._lock = threading.RLock()

    # ------------------------------------------------------------------
    # Core operations
    # ------------------------------------------------------------------
    def get_or_create(self, session_id: Optional[str] = None) -> tuple[str, SessionEntry]:
        """Return a live session, creating a new one if needed.

        If ``session_id`` is provided but has expired, a fresh entry is created
        under the same id so the client can keep using it.
        """
        now = self._clock()
        with self._lock:
            if session_id:
                entry = self._drop_if_expired(session_id, now)
                if entry is not None:
                    entry.last_used_at = now
                    return session_id, entry

            new_id = session_id or uuid.uuid4().hex
            entry = SessionEntry(
                value=self._factory(), created_at=now, last_used_at=now
            )
            self._sessions[new_id] = entry
            return new_id, entry

    def get(self, session_id: str) -> Optional[SessionEntry]:
        """Return a live session (refreshing its idle timer) or None."""
        now = self._clock()
        with self._lock:
            entry = self._drop_if_expired(session_id, now)
            if entry is not None:
                entry.last_used_at = now
            return entry

    def reset(self, session_id: str) -> None:
        """Forget a session immediately."""
        with self._lock:
            self._sessions.pop(session_id, None)

    def active_count(self) -> int:
        """Number of live (non-expired) sessions."""
        self.sweep()
        with self._lock:
            return len(self._sessions)

    def sweep(self) -> None:
        """Remove all expired sessions."""
        now = self._clock()
        with self._lock:
            for session_id in list(self._sessions):
                self._drop_if_expired(session_id, now)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------
    def _drop_if_expired(self, session_id: str, now: float) -> Optional[SessionEntry]:
        """Return the entry, deleting it first if it has expired."""
        entry = self._sessions.get(session_id)
        if entry is None:
            return None
        if self._is_expired(entry, now):
            del self._sessions[session_id]
            return None
        return entry

    def _is_expired(self, entry: SessionEntry, now: float) -> bool:
        idle_too_long = (now - entry.last_used_at) > self._idle_ttl
        alive_too_long = (now - entry.created_at) > self._max_ttl
        return idle_too_long or alive_too_long
