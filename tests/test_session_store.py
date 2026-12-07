"""Offline tests for the session store and rate limiter (no API calls).

Uses a fake clock and a fake factory, so these run instantly and never touch
the model or the network.
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.rate_limit import RateLimiter, client_ip_from
from api.session_store import SessionStore


class FakeClock:
    """Controllable clock so TTL behaviour can be tested without sleeping."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class CounterFactory:
    """Factory that hands out distinguishable values ({"id": 1, 2, ...})."""

    def __init__(self) -> None:
        self.count = 0

    def __call__(self) -> dict:
        self.count += 1
        return {"id": self.count}


class TestSessionStore(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.factory = CounterFactory()
        self.store = SessionStore(
            factory=self.factory,
            idle_ttl=10,
            max_ttl=100,
            clock=self.clock,
        )

    def test_creates_new_session(self):
        session_id, entry = self.store.get_or_create()
        self.assertTrue(session_id)
        self.assertEqual(entry.value, {"id": 1})

    def test_reuses_existing_session(self):
        session_id, first = self.store.get_or_create()
        _, second = self.store.get_or_create(session_id)
        self.assertIs(first, second)
        self.assertEqual(self.store.active_count(), 1)

    def test_idle_expiry(self):
        session_id, _ = self.store.get_or_create()
        self.clock.advance(11)  # beyond idle_ttl=10
        self.assertIsNone(self.store.get(session_id))
        # A fresh entry is created under the same id, with a new value.
        new_id, entry = self.store.get_or_create(session_id)
        self.assertEqual(new_id, session_id)
        self.assertEqual(entry.value, {"id": 2})

    def test_idle_timer_resets_on_access(self):
        session_id, _ = self.store.get_or_create()
        self.clock.advance(8)
        self.assertIsNotNone(self.store.get(session_id))  # refreshes idle timer
        self.clock.advance(8)  # 16s since creation but only 8s since access
        self.assertIsNotNone(self.store.get(session_id))

    def test_absolute_max_expiry(self):
        session_id, _ = self.store.get_or_create()
        # Access every few seconds so idle_ttl never trips, but max_ttl=100 does.
        for _ in range(12):
            self.clock.advance(9)
            self.store.get(session_id)
        self.assertIsNone(self.store.get(session_id))

    def test_reset_removes_session(self):
        session_id, _ = self.store.get_or_create()
        self.store.reset(session_id)
        self.assertIsNone(self.store.get(session_id))

    def test_active_count_excludes_expired(self):
        first, _ = self.store.get_or_create()
        second, _ = self.store.get_or_create()
        self.assertEqual(self.store.active_count(), 2)
        self.clock.advance(11)
        self.assertEqual(self.store.active_count(), 0)


class TestRateLimiter(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.limiter = RateLimiter(max_calls=2, window_seconds=60, clock=self.clock)

    def test_allows_up_to_limit_then_blocks(self):
        self.assertTrue(self.limiter.allow("s1"))
        self.assertTrue(self.limiter.allow("s1"))
        self.assertFalse(self.limiter.allow("s1"))

    def test_window_slides(self):
        self.assertTrue(self.limiter.allow("s1"))
        self.assertTrue(self.limiter.allow("s1"))
        self.assertFalse(self.limiter.allow("s1"))
        self.clock.advance(61)
        self.assertTrue(self.limiter.allow("s1"))

    def test_keys_are_independent(self):
        self.assertTrue(self.limiter.allow("a"))
        self.assertTrue(self.limiter.allow("a"))
        self.assertFalse(self.limiter.allow("a"))
        self.assertTrue(self.limiter.allow("b"))

    def test_reset_clears_key(self):
        self.assertTrue(self.limiter.allow("s1"))
        self.assertTrue(self.limiter.allow("s1"))
        self.assertFalse(self.limiter.allow("s1"))
        self.limiter.reset("s1")
        self.assertTrue(self.limiter.allow("s1"))


class TestClientIp(unittest.TestCase):
    def test_forwarded_for_first_hop(self):
        headers = {"x-forwarded-for": "1.2.3.4, 5.6.7.8"}
        self.assertEqual(client_ip_from(headers, "9.9.9.9"), "1.2.3.4")

    def test_real_ip_fallback(self):
        self.assertEqual(client_ip_from({"x-real-ip": "7.7.7.7"}, "9.9.9.9"), "7.7.7.7")

    def test_client_host_fallback(self):
        self.assertEqual(client_ip_from({}, "9.9.9.9"), "9.9.9.9")

    def test_unknown(self):
        self.assertEqual(client_ip_from({}, None), "unknown")


class TestIpRateLimit(unittest.TestCase):
    def test_thirty_per_three_hours(self):
        clock = FakeClock()
        limiter = RateLimiter(max_calls=30, window_seconds=10800, clock=clock)
        for _ in range(30):
            self.assertTrue(limiter.allow("1.2.3.4"))
        self.assertFalse(limiter.allow("1.2.3.4"))
        clock.advance(10801)
        self.assertTrue(limiter.allow("1.2.3.4"))

    def test_ips_are_independent(self):
        limiter = RateLimiter(max_calls=1, window_seconds=10800, clock=FakeClock())
        self.assertTrue(limiter.allow("1.1.1.1"))
        self.assertFalse(limiter.allow("1.1.1.1"))
        self.assertTrue(limiter.allow("2.2.2.2"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
