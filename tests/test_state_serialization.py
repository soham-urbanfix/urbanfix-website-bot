"""Offline tests for session state (de)serialization (no API calls)."""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lead_collector import LeadCollector
from metrics import Metrics, Outcome


class NoopClient:
    def complete_json(self, *args, **kwargs):
        return None


class TestMetricsSerialization(unittest.TestCase):
    def test_roundtrip(self):
        metrics = Metrics()
        metrics.record(Outcome.ANSWERED)
        metrics.record(Outcome.ANSWERED)
        metrics.record(Outcome.PRICING_REFERRAL)

        counts = metrics.to_counts()
        self.assertEqual(counts["answered"], 2)
        self.assertEqual(counts["pricing_referral"], 1)

        restored = Metrics.from_counts(counts)
        self.assertEqual(restored.summary()["counts"], metrics.summary()["counts"])


class TestCollectorSerialization(unittest.TestCase):
    def test_roundtrip(self):
        collector = LeadCollector(NoopClient(), ["name", "phone"], kind="lead")
        collector.data = {"name": "Rahul Sharma"}

        state = collector.to_state()
        restored = LeadCollector.from_state(NoopClient(), state)

        self.assertEqual(restored.data, collector.data)
        self.assertEqual(restored.required, ["name", "phone"])
        self.assertEqual(restored.kind, "lead")
        self.assertEqual(restored.next_missing(), "phone")


if __name__ == "__main__":
    unittest.main(verbosity=2)
