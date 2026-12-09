"""Offline tests for lead field validation (no API calls).

The important case: a sentence such as "Jay Patel who is the founder" must NOT
be accepted as a person's name.
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import CONTACT_EMAIL
from lead_collector import LeadCollector


class NoopClient:
    """Returns no extraction, forcing the deterministic validation path."""

    def complete_json(self, *args, **kwargs):
        return None


def make_collector(fields=("name",)) -> LeadCollector:
    return LeadCollector(NoopClient(), list(fields), kind="lead")


class SentenceClient:
    """Simulates the model extracting the whole sentence as the name."""

    def complete_json(self, *args, **kwargs):
        return {
            "name": "Jay Patel who is the founder",
            "phone": None,
            "email": None,
            "subject": None,
        }


class TestNameValidation(unittest.TestCase):
    def test_accepts_simple_name(self):
        collector = make_collector()
        self.assertTrue(collector._set("name", "Rahul Sharma"))
        self.assertEqual(collector.data["name"], "Rahul Sharma")

    def test_rejects_sentence_like_name(self):
        collector = make_collector()
        self.assertFalse(collector._set("name", "Jay Patel who is the founder"))
        self.assertNotIn("name", collector.data)

    def test_rejects_role_word(self):
        collector = make_collector()
        self.assertFalse(collector._set("name", "founder"))

    def test_strips_spoken_prefix(self):
        collector = make_collector()
        self.assertTrue(collector._set("name", "my name is Rahul Sharma"))
        self.assertEqual(collector.data["name"], "Rahul Sharma")

    def test_rejects_digits_and_email(self):
        collector = make_collector()
        self.assertFalse(collector._set("name", "Jay Patel 2"))
        self.assertFalse(collector._set("name", "jay@example.com"))

    def test_submit_reasks_on_invalid_name(self):
        collector = make_collector()
        reply, done = collector.submit("Jay Patel who is the founder")
        self.assertFalse(done)
        self.assertIn("full name", reply.lower())
        self.assertNotIn("name", collector.data)

    def test_submit_accepts_valid_name(self):
        collector = make_collector()
        reply, done = collector.submit("Rahul Sharma")
        self.assertTrue(done)
        self.assertEqual(collector.data["name"], "Rahul Sharma")

    def test_extraction_returning_sentence_is_rejected(self):
        # Even if the model hands back the whole sentence, it must not be saved.
        collector = LeadCollector(SentenceClient(), ["name"], kind="lead")
        reply, done = collector.submit("Jay Patel who is the founder")
        self.assertFalse(done)
        self.assertNotIn("name", collector.data)
        self.assertIn("full name", reply.lower())


class TestReservedCompanyDetails(unittest.TestCase):
    """The company's own details must not be accepted as a visitor's lead."""

    def test_reserved_email_exact(self):
        collector = make_collector(("email",))
        self.assertFalse(collector._set("email", CONTACT_EMAIL))

    def test_reserved_email_domain(self):
        collector = make_collector(("email",))
        self.assertFalse(collector._set("email", "someone@theurbanfix.com"))

    def test_reserved_phone_variants(self):
        collector = make_collector(("phone",))
        self.assertFalse(collector._set("phone", "+91 6357510335"))
        self.assertFalse(collector._set("phone", "6357510335"))

    def test_reserved_founder_name(self):
        collector = make_collector()
        self.assertFalse(collector._set("name", "Jay Patel"))
        self.assertFalse(collector._set("name", "jay patel"))

    def test_fuzzy_reserved_name_blocked(self):
        collector = make_collector()
        self.assertFalse(collector._set("name", "Jaay Patel"))

    def test_middle_name_separates_founder(self):
        collector = make_collector()
        self.assertTrue(collector._set("name", "Jay Kumar Patel"))
        self.assertEqual(collector.data["name"], "Jay Kumar Patel")

    def test_refusal_is_not_a_name(self):
        collector = make_collector()
        self.assertFalse(collector._set("name", "no"))

    def test_valid_personal_details_still_accepted(self):
        collector = make_collector(("name", "phone", "email"))
        self.assertTrue(collector._set("name", "Rahul Sharma"))
        self.assertTrue(collector._set("phone", "9876543210"))
        self.assertTrue(collector._set("email", "rahul@example.com"))

    def test_submit_rejects_reserved_name(self):
        collector = make_collector(("name",))
        reply, done = collector.submit("Jay Patel")
        self.assertFalse(done)
        self.assertIn("middle name", reply.lower())
        self.assertNotIn("name", collector.data)

    def test_submit_rejects_fuzzy_reserved_name(self):
        collector = make_collector(("name",))
        reply, done = collector.submit("Jaay Patel")
        self.assertFalse(done)
        self.assertIn("middle name", reply.lower())
        self.assertNotIn("name", collector.data)

    def test_submit_rejects_reserved_phone(self):
        collector = make_collector(("phone",))
        reply, done = collector.submit("+91 6357510335")
        self.assertFalse(done)
        self.assertIn("own phone number", reply.lower())
        self.assertNotIn("phone", collector.data)

    def test_submit_rejects_reserved_email(self):
        collector = make_collector(("email",))
        reply, done = collector.submit(CONTACT_EMAIL)
        self.assertFalse(done)
        self.assertIn("own email", reply.lower())
        self.assertNotIn("email", collector.data)


class TestOtherFields(unittest.TestCase):
    def test_email_and_phone(self):
        collector = make_collector(("email", "phone"))
        self.assertTrue(collector._set("email", "raj@example.com"))
        self.assertTrue(collector._set("phone", "+91 98123 45678"))
        self.assertEqual(collector.data["email"], "raj@example.com")

    def test_invalid_email_rejected(self):
        collector = make_collector(("email",))
        self.assertFalse(collector._set("email", "not-an-email"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
