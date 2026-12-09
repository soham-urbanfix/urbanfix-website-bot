"""Offline tests for the Upstash REST session store, backend and limiter."""

from __future__ import annotations

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.rate_limit import UpstashRateLimiter
from api.session_backend import RedisBackend
from api.upstash_session import UpstashSessionStore


class FakeUpstash:
    """In-memory stand-in for UpstashRestClient.execute()."""

    def __init__(self) -> None:
        self.data: dict[str, object] = {}
        self.expiry: dict[str, float] = {}

    def execute(self, *args):
        command = str(args[0]).upper()
        if command == "SET":
            key, value, options = args[1], args[2], args[3:]
            if "NX" in options and key in self.data:
                return None
            self.data[key] = value
            if "EX" in options:
                self.expiry[key] = time.time() + int(options[options.index("EX") + 1])
            if "PX" in options:
                self.expiry[key] = time.time() + int(options[options.index("PX") + 1]) / 1000
            return "OK"
        if command == "GET":
            return self.data.get(args[1])
        if command == "DEL":
            existed = self.data.pop(args[1], None) is not None
            self.expiry.pop(args[1], None)
            return 1 if existed else 0
        if command == "INCR":
            value = int(self.data.get(args[1], 0)) + 1
            self.data[args[1]] = value
            return value
        if command == "EXPIRE":
            return 1
        raise ValueError(f"Unsupported command: {command}")


class FakeMetrics:
    def summary(self) -> dict:
        return {"counts": {"answered": 1}}


class FakeBot:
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


class TestUpstashSessionStore(unittest.TestCase):
    def setUp(self) -> None:
        self.client = FakeUpstash()
        self.now = 1000.0
        self.store = UpstashSessionStore(
            self.client, idle_ttl=50, max_ttl=200, now_func=lambda: self.now
        )

    def test_save_and_load_roundtrip(self):
        state = {"created_at": self.now, "history": [{"role": "user", "content": "hi"}]}
        self.store.save("s1", state)
        loaded = self.store.load("s1")
        self.assertEqual(loaded["history"][0]["content"], "hi")

    def test_absolute_max_expiry(self):
        self.store.save("old", {"created_at": self.now - 300, "history": []})
        self.assertIsNone(self.store.load("old"))

    def test_lock_acquire_and_release(self):
        token = self.store.acquire_lock("s1")
        self.assertIsNotNone(token)
        self.assertIsNone(self.store.acquire_lock("s1"))
        self.store.release_lock("s1", token)
        self.assertIsNotNone(self.store.acquire_lock("s1"))

    def test_active_count_is_zero(self):
        self.store.save("s1", {"created_at": self.now})
        self.assertEqual(self.store.active_count(), 0)


class TestUpstashBackend(unittest.TestCase):
    def setUp(self) -> None:
        self.store = UpstashSessionStore(FakeUpstash(), idle_ttl=50, max_ttl=200)
        self.backend = RedisBackend(FakeBot, self.store)

    def test_state_persists_across_turns(self):
        session_id, first = self.backend.handle("s1", "hi")
        self.assertEqual((session_id, first), ("s1", "echo:hi:1"))
        _, second = self.backend.handle("s1", "again")
        self.assertEqual(second, "echo:again:3")

    def test_metrics_and_reset(self):
        self.backend.handle("s1", "hi")
        summary = self.backend.metrics("s1")
        self.assertEqual(summary["counts"]["answered"], 1)
        self.backend.reset("s1")
        self.assertIsNone(self.backend.metrics("s1"))


class TestUpstashRateLimiter(unittest.TestCase):
    def setUp(self) -> None:
        self.limiter = UpstashRateLimiter(
            FakeUpstash(), max_calls=2, window_seconds=60, prefix="rl:test:"
        )

    def test_fixed_window_limit(self):
        self.assertTrue(self.limiter.allow("ip1"))
        self.assertTrue(self.limiter.allow("ip1"))
        self.assertFalse(self.limiter.allow("ip1"))

    def test_reset_clears_key(self):
        self.limiter.allow("ip1")
        self.limiter.allow("ip1")
        self.assertFalse(self.limiter.allow("ip1"))
        self.limiter.reset("ip1")
        self.assertTrue(self.limiter.allow("ip1"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
