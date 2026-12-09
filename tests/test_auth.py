"""Offline tests for the optional shared-secret API auth."""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.auth import is_authorized


class TestApiAuth(unittest.TestCase):
    def test_disabled_when_no_expected_token(self):
        self.assertTrue(is_authorized(None, ""))
        self.assertTrue(is_authorized("anything", ""))

    def test_requires_token_when_configured(self):
        self.assertFalse(is_authorized(None, "secret"))
        self.assertFalse(is_authorized("", "secret"))

    def test_accepts_correct_token(self):
        self.assertTrue(is_authorized("secret", "secret"))

    def test_rejects_wrong_token(self):
        self.assertFalse(is_authorized("wrong", "secret"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
