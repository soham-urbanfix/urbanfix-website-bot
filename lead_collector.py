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
            self.data["email"] = value.lower()
        elif field == "phone":
            digits = re.sub(r"\D", "", value)
            if not 7 <= len(digits) <= 15:
                return False
            self.data["phone"] = value
        elif field == "name":
            # A name should not be an email or contain digits.
            if "@" in value or any(ch.isdigit() for ch in value):
                return False
            if not 2 <= len(value) <= 60:
                return False
            self.data["name"] = value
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
