"""Collects contact details from a visitor over several turns.

Two flows use it:
- kind="lead"       : name, phone, email, subject (a sales/business lead).
- kind="escalation" : name, email (so the team can reply to an unsolved query).

The model is used only to *extract* fields from free text; progress and
validation are deterministic so the flow never gets stuck or stores bad data.
"""

from __future__ import annotations

import json
import re
from typing import Optional

from config import (
    COMPANY_EMAIL_ADDRESSES,
    COMPANY_EMAIL_DOMAIN,
    COMPANY_PHONE_LAST10,
    RESERVED_LEAD_NAMES,
)
from groq_client import GroqClient
from prompts import LEAD_EXTRACTION_PROMPT

# Loose but safe patterns. Full-match email check prevents junk; phone accepts
# spaces, dashes and parentheses so international formats work.
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\+?\d[\d\s\-()]{5,}\d")

# The question asked for each field, in collection order.
FIELD_QUESTIONS = {
    "name": "May I have your full name?",
    "phone": "What is the best phone number to reach you on?",
    "email": "What is your email address?",
    "subject": "What would you like to discuss or get done? (for example: a Citiconn demo, a dedicated team, or event ticketing)",
}

FIELD_LABELS = {
    "name": "name",
    "phone": "phone number",
    "email": "email address",
    "subject": "subject",
}

# Reject sentence-like "names" such as "Jay Patel who is the founder". A person's
# name is short and should not contain question/role words.
NAME_STOPWORDS = {
    "who", "is", "are", "am", "the", "i", "my", "name", "founder", "cofounder",
    "co-founder", "ceo", "cto", "coo", "manager", "director", "and", "of", "at",
    "from", "company", "urbanfix", "please", "hi", "hello", "thanks",
    # Refusals should never be stored as a name.
    "no", "nope", "none", "na", "n/a", "skip", "nothing", "anonymous", "later",
    "notnow", "dont", "don't", "not",
}
# Letters, spaces and the few punctuation marks real names use. 2-60 chars.
NAME_RE = re.compile(r"[A-Za-z][A-Za-z .'\-]{1,59}")


class LeadCollector:
    """Stateful helper that fills a small set of fields across turns."""

    def __init__(
        self,
        client: GroqClient,
        required_fields: list[str],
        kind: str = "lead",
        initial_text: str = "",
    ) -> None:
        self.client = client
        self.required = list(required_fields)
        self.kind = kind
        self.data: dict[str, str] = {}
        # The message that triggered collection may already contain details
        # (for example an email or a described subject). Only use extraction
        # and regex here - never the bare-name fallback, because the trigger is
        # usually a full sentence, not a name.
        if initial_text:
            self._extract(initial_text)
            self._regex_fill(initial_text)

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    def to_state(self) -> dict:
        """Serializable snapshot for persisting an in-progress collection."""
        return {
            "kind": self.kind,
            "required": list(self.required),
            "data": dict(self.data),
        }

    @classmethod
    def from_state(cls, client: GroqClient, state: dict) -> "LeadCollector":
        """Rebuild a collector from a stored ``to_state()`` snapshot."""
        collector = cls(
            client,
            list(state.get("required", [])),
            kind=state.get("kind", "lead"),
        )
        collector.data = dict(state.get("data", {}))
        return collector

    def next_missing(self) -> Optional[str]:
        """Return the next required field without a value, or None."""
        for field in self.required:
            if field not in self.data:
                return field
        return None

    def is_complete(self) -> bool:
        return self.next_missing() is None

    def start_prompt(self) -> str:
        """Opening line plus the first question."""
        field = self.next_missing()
        if field is None:
            return ""
        if self.kind == "escalation":
            intro = "Let me forward this to the UrbanFix team so they can help you properly."
        else:
            intro = "Great - let me take a few quick details so the UrbanFix team can get back to you."
        return f"{intro} {FIELD_QUESTIONS[field]}"

    def submit(self, text: str) -> tuple[str, bool]:
        """Process one visitor message.

        Returns ``(reply, done)``. When ``done`` is True the reply is empty and
        the caller should send the collected data.
        """
        current = self.next_missing()
        before = set(self.data)

        # Reject the company's own details before the model can extract them.
        if current:
            reserved = self._reserved_message(current, text)
            if reserved:
                return f"{reserved} {FIELD_QUESTIONS[current]}", False

        self._extract(text)
        self._regex_fill(text)
        self._fallback_fill(text, current)

        if self.is_complete():
            return "", True

        next_field = self.next_missing()
        captured_other = (set(self.data) - before) and current == next_field
        parts: list[str] = []
        # Only complain about bad input if nothing at all was captured, so a
        # visitor who volunteers a different field is not wrongly corrected.
        if current and current == next_field and text.strip() and not captured_other:
            parts.append(
                f"Sorry, that doesn't look like a valid {FIELD_LABELS[current]}."
            )
        parts.append(FIELD_QUESTIONS[next_field])
        return " ".join(parts), False

    # ------------------------------------------------------------------
    # Field capture helpers
    # ------------------------------------------------------------------
    def _set(self, field: str, value: str) -> bool:
        """Validate and store one field. Returns True when accepted."""
        if not isinstance(value, str):
            return False
        value = value.strip()
        if not value:
            return False

        if field == "email":
            if not EMAIL_RE.fullmatch(value):
                return False
            if self._is_reserved_email(value):
                return False
            self.data["email"] = value.lower()
        elif field == "phone":
            digits = re.sub(r"\D", "", value)
            if not 7 <= len(digits) <= 15:
                return False
            if self._is_reserved_phone(value):
                return False
            self.data["phone"] = value
        elif field == "name":
            # Strip phrases like "my name is" before validating.
            cleaned = self._clean_name(value)
            # A name should not be an email, contain digits, or look like a
            # sentence. This blocks e.g. "Jay Patel who is the founder".
            if "@" in cleaned or any(ch.isdigit() for ch in cleaned):
                return False
            if not 2 <= len(cleaned) <= 60:
                return False
            if not NAME_RE.fullmatch(cleaned):
                return False
            words = cleaned.split()
            if not 1 <= len(words) <= 4:
                return False
            if any(word.strip(".'-").lower() in NAME_STOPWORDS for word in words):
                return False
            if self._is_reserved_name(cleaned):
                return False
            self.data["name"] = " ".join(words)
        elif field == "subject":
            if len(value) < 2:
                return False
            self.data["subject"] = value[:300]
        return True

    def _extract(self, text: str) -> None:
        """Use the model to pull any fields present in the message."""
        prompt = LEAD_EXTRACTION_PROMPT.format(
            current_field=self.next_missing() or "all",
            collected=json.dumps(self.data),
            message=text,
        )
        try:
            result = self.client.complete_json(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                max_tokens=300,
            )
        except Exception:  # noqa: BLE001 - extraction is best-effort only
            result = None
        if not isinstance(result, dict):
            return
        for field in self.required:
            if field not in self.data and result.get(field):
                self._set(field, result[field])

    def _regex_fill(self, text: str) -> None:
        """Deterministically grab email/phone, independent of the model."""
        if "email" in self.required and "email" not in self.data:
            match = EMAIL_RE.search(text)
            if match:
                self._set("email", match.group(0))
        if "phone" in self.required and "phone" not in self.data:
            match = PHONE_RE.search(text)
            if match:
                self._set("phone", match.group(0))

    def _fallback_fill(self, text: str, current: Optional[str]) -> None:
        """Handle simple answers (a bare name or subject) without the model."""
        if not current or current in self.data:
            return
        if current == "name" and self._looks_like_name(text):
            self._set("name", self._clean_name(text))
        elif current == "subject":
            self._set("subject", text)

    @staticmethod
    def _clean_name(text: str) -> str:
        """Strip phrases like "my name is" so only the name remains."""
        cleaned = text.strip()
        for prefix in ("my name is ", "i am ", "i'm ", "this is ", "name:"):
            if cleaned.lower().startswith(prefix):
                cleaned = cleaned[len(prefix):].strip()
                break
        return cleaned

    @classmethod
    def _looks_like_name(cls, text: str) -> bool:
        cleaned = cls._clean_name(text)
        if "@" in cleaned or not cleaned:
            return False
        if not 2 <= len(cleaned) <= 60:
            return False
        return 1 <= len(cleaned.split()) <= 4

    # ------------------------------------------------------------------
    # Reserved-info guardrails (the company's own details)
    # ------------------------------------------------------------------
    @staticmethod
    def _is_reserved_email(value: str) -> bool:
        email = value.strip().lower()
        if email in COMPANY_EMAIL_ADDRESSES:
            return True
        if "@" in email:
            domain = email.split("@", 1)[1]
            return domain == COMPANY_EMAIL_DOMAIN or domain.endswith(
                "." + COMPANY_EMAIL_DOMAIN
            )
        return False

    @staticmethod
    def _is_reserved_phone(value: str) -> bool:
        digits = re.sub(r"\D", "", value)
        return len(digits) >= 10 and digits[-10:] == COMPANY_PHONE_LAST10

    @staticmethod
    def _normalize_name(value: str) -> str:
        """Lowercase, letters-only, collapse repeated letters (Jaay -> Jay)."""
        text = re.sub(r"[^a-z ]", "", value.lower())
        text = re.sub(r"(.)\1+", r"\1", text)
        return text.replace(" ", "")

    def _is_reserved_name(self, value: str) -> bool:
        cleaned = self._clean_name(value)
        # A middle name or suffix separates the visitor from the founder
        # (e.g. "Jay Kumar Patel" or "Jay Patel Jr"), so only 2-word names match.
        if len(cleaned.split()) > 2:
            return False
        candidate = self._normalize_name(cleaned)
        return any(
            candidate == self._normalize_name(reserved)
            for reserved in RESERVED_LEAD_NAMES
        )

    def _reserved_message(self, field: str, text: str) -> Optional[str]:
        """Return a specific re-ask message if the input uses company details."""
        if field == "email":
            match = EMAIL_RE.search(text)
            candidate = match.group(0) if match else text
            if self._is_reserved_email(candidate):
                return (
                    "Please use your own email address - the company's contact "
                    "email can't be submitted here."
                )
        elif field == "phone":
            if self._is_reserved_phone(text):
                return (
                    "Please use your own phone number - the company's contact "
                    "number can't be submitted here."
                )
        elif field == "name":
            if self._is_reserved_name(text):
                return (
                    "Jay Patel is also our founder's name. To avoid confusion, "
                    "please add your middle name (for example, Jay Kumar Patel)."
                )
        return None
