"""Offline tests for the Redis session store and backends.

A tiny FakeRedis replaces a real Redis server, and a FakeBot replaces the model
bot, so these tests run instantly with no network and no API key.
"""

from __future__ import annotations

import fnmatch
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.rate_limit import RedisRateLimiter
from api.redis_session import RedisSessionStore
from api.session_backend import InMemoryBackend, RedisBackend, SessionBusyError


class FakeRedis:
    """Minimal in-memory subset of the redis-py client used by the store."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}
        self._expiry: dict[str, float] = {}

    def _purge(self, key: str) -> bool:
        expiry = self._expiry.get(key)
        if expiry is not None and expiry <= time.time():
            self._data.pop(key, None)
            self._expiry.pop(key, None)
            return True
        return False

    def get(self, key: str):
        self._purge(key)
        return self._data.get(key)

    def set(self, key: str, value, ex=None, px=None, nx=False):
        if nx and self.get(key) is not None:
            return None
        self._data[key] = value
        if ex is not None:
            self._expiry[key] = time.time() + ex
        elif px is not None:
            self._expiry[key] = time.time() + px / 1000.0
        else:
            self._expiry.pop(key, None)
        return True

    def delete(self, key: str) -> int:
        existed = key in self._data
        self._data.pop(key, None)
        self._expiry.pop(key, None)
        return 1 if existed else 0

    def incr(self, key: str) -> int:
        self._purge(key)
        value = int(self._data.get(key, 0)) + 1
        self._data[key] = value
        return value

    def expire(self, key: str, seconds: int) -> bool:
        if key in self._data:
            self._expiry[key] = time.time() + seconds
            return True
        return False

    def scan_iter(self, match=None):
        for key in list(self._data):
            if self._purge(key):
                continue
            if match and not fnmatch.fnmatch(key, match):
                continue
            yield key


class FakeMetrics:
    def summary(self) -> dict:
        return {"counts": {"answered": 1}}


class FakeBot:
    """Stand-in for UrbanAssistBot with the same state methods."""

    def __init__(self, history=None) -> None:
        self.history = list(history or [])
        self.metrics = FakeMetrics()

    @classmethod
    def from_state(cls, state: dict) -> "FakeBot":
        return cls(state.get("history") or [])

    def handle(self, message: str) -> str:
        self.history.append({"role": "user", "content": message})
        reply = f"echo:{message}:{len(self.history)}"
        self.history.append({"role": "assistant", "content": reply})
        return reply

    def to_state(self) -> dict:
        return {
            "history": self.history[-12:],
            "collector": None,
            "pending_query": "",
            "metrics": {"answered": 1},
        }


class TestRedisSessionStore(unittest.TestCase):
    def setUp(self) -> None:
        self.redis = FakeRedis()
        self.now = 1000.0
        self.store = RedisSessionStore(
            self.redis,
            idle_ttl=50,
            max_ttl=200,
            now_func=lambda: self.now,
        )

    def test_save_and_load_roundtrip(self):
        state = {"created_at": self.now, "history": [{"role": "user", "content": "hi"}]}
        self.store.save("s1", state)
        loaded = self.store.load("s1")
        self.assertEqual(loaded["history"][0]["content"], "hi")

    def test_absolute_max_expiry(self):
        state = {"created_at": self.now - 300, "history": []}
        self.store.save("old", state)
        self.assertIsNone(self.store.load("old"))
        self.assertIsNone(self.redis.get("urbanassist:sess:old"))

    def test_delete_and_active_count(self):
        self.store.save("a", {"created_at": self.now})
        self.store.save("b", {"created_at": self.now})
        self.assertEqual(self.store.active_count(), 2)
        self.store.delete("a")
        self.assertEqual(self.store.active_count(), 1)

    def test_lock_acquire_and_release(self):
        token = self.store.acquire_lock("s1")
        self.assertIsNotNone(token)
        self.assertIsNone(self.store.acquire_lock("s1"))  # already locked
        self.store.release_lock("s1", token)
        self.assertIsNotNone(self.store.acquire_lock("s1"))


class TestRedisBackend(unittest.TestCase):
    def setUp(self) -> None:
        self.store = RedisSessionStore(FakeRedis(), idle_ttl=50, max_ttl=200)
        self.backend = RedisBackend(FakeBot, self.store)

    def test_state_persists_across_turns(self):
        session_id, first = self.backend.handle("s1", "hi")
        self.assertEqual((session_id, first), ("s1", "echo:hi:1"))
        _, second = self.backend.handle("s1", "again")
        self.assertEqual(second, "echo:again:3")  # history was restored

    def test_generates_session_id(self):
        session_id, _ = self.backend.handle(None, "hi")
        self.assertTrue(session_id)
        self.assertIsNotNone(self.store.load(session_id))

    def test_metrics_and_reset(self):
        self.backend.handle("s1", "hi")
        summary = self.backend.metrics("s1")
        self.assertEqual(summary["counts"]["answered"], 1)
        self.backend.reset("s1")
        self.assertIsNone(self.backend.metrics("s1"))

    def test_busy_session_raises(self):
        token = self.store.acquire_lock("s1")
        self.assertIsNotNone(token)
        try:
            with self.assertRaises(SessionBusyError):
                self.backend.handle("s1", "hi")
        finally:
            self.store.release_lock("s1", token)


class TestRedisRateLimiter(unittest.TestCase):
    def setUp(self) -> None:
        self.redis = FakeRedis()
        self.limiter = RedisRateLimiter(
            self.redis, max_calls=2, window_seconds=60, prefix="rl:test:"
        )

    def test_fixed_window_limit(self):
        self.assertTrue(self.limiter.allow("ip1"))
        self.assertTrue(self.limiter.allow("ip1"))
        self.assertFalse(self.limiter.allow("ip1"))

    def test_keys_are_independent(self):
        self.assertTrue(self.limiter.allow("a"))
        self.assertTrue(self.limiter.allow("a"))
        self.assertFalse(self.limiter.allow("a"))
        self.assertTrue(self.limiter.allow("b"))

    def test_reset_clears_key(self):
        self.limiter.allow("ip1")
        self.limiter.allow("ip1")
        self.assertFalse(self.limiter.allow("ip1"))
        self.limiter.reset("ip1")
        self.assertTrue(self.limiter.allow("ip1"))

    def test_expiry_set_on_first_hit(self):
        self.limiter.allow("ip1")
        self.assertIn("rl:test:ip1", self.redis._expiry)


class TestInMemoryBackend(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = InMemoryBackend(FakeBot, idle_ttl=50, max_ttl=200)

    def test_state_persists_across_turns(self):
        _, first = self.backend.handle("s1", "hi")
        _, second = self.backend.handle("s1", "again")
        self.assertEqual(first, "echo:hi:1")
        self.assertEqual(second, "echo:again:3")

    def test_reset_clears_metrics(self):
        self.backend.handle("s1", "hi")
        self.assertIsNotNone(self.backend.metrics("s1"))
        self.backend.reset("s1")
        self.assertIsNone(self.backend.metrics("s1"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
