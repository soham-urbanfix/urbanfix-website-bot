"""Urban Assist orchestration.

This is the brain of the terminal bot. For each visitor message it either:
1. answers / navigates / refers (pricing, careers) via the model, or
2. starts a lead or escalation collection flow, then emails the team.

All decision-making stays here so the terminal loop in main.py stays trivial
and the logic is easy to follow during handover.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Optional

from config import (
    CHAT_LOG_FILE,
    CONTACT_EMAIL,
    CONTACT_PHONE,
    MAX_HISTORY_MESSAGES,
)
import guardrails
from email_service import EmailService
from groq_client import GroqClient
from knowledge_base import url_for
from lead_collector import LeadCollector
from metrics import Metrics, Outcome
from prompts import VALID_ACTIONS, VALID_INTENTS, build_system_prompt

# Fields collected for a business lead (requirement: name, phone, email, subject).
LEAD_FIELDS = ["name", "phone", "email", "subject"]
# For escalations we only need enough to reply: name and email.
ESCALATION_FIELDS = ["name", "email"]


class UrbanAssistBot:
    """A single chat session with one visitor."""

    def __init__(self) -> None:
        self.client = GroqClient()
        self.email = EmailService()
        self.metrics = Metrics()
        self.system_prompt = build_system_prompt()
        self.history: list[dict[str, str]] = []
        self.session_id = uuid.uuid4().hex[:8]
        self.collector: Optional[LeadCollector] = None
        self.pending_query: str = ""
        # Contact details already captured this session, reused for escalation.
        self.known_contact: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def handle(self, user_text: str) -> str:
        """Process one visitor message and return the reply to display."""
        text = user_text.strip()
        if self.collector is not None:
            return self._handle_collection(text)
        return self._handle_normal(text)

    def metrics_summary(self) -> str:
        return self.metrics.format_summary()

    # ------------------------------------------------------------------
    # State (de)serialization for Redis / external session stores
    # ------------------------------------------------------------------
    def to_state(self) -> dict:
        """Return a JSON-serializable snapshot of this conversation.

        Only data is stored (history, in-progress collector, metrics); the
        Groq client and other live objects are recreated on restore.
        """
        return {
            "history": list(self.history[-MAX_HISTORY_MESSAGES:]),
            "collector": self.collector.to_state() if self.collector else None,
            "pending_query": self.pending_query,
            "known_contact": dict(self.known_contact),
            "metrics": self.metrics.to_counts(),
        }

    @classmethod
    def from_state(cls, state: dict) -> "UrbanAssistBot":
        """Rebuild a bot from a stored ``to_state()`` snapshot."""
        bot = cls()
        bot.history = list(state.get("history") or [])
        bot.pending_query = state.get("pending_query", "")
        bot.known_contact = dict(state.get("known_contact") or {})
        collector_state = state.get("collector")
        if collector_state:
            bot.collector = LeadCollector.from_state(bot.client, collector_state)
        bot.metrics = Metrics.from_counts(state.get("metrics", {}))
        return bot

    # ------------------------------------------------------------------
    # Normal conversation
    # ------------------------------------------------------------------
    def _handle_normal(self, text: str) -> str:
        # Block obvious prompt-injection attempts before they reach the model.
        if guardrails.detect_injection(text):
            reply = guardrails.safe_injection_reply()
            self._finish_turn(
                text, reply, Outcome.ANSWERED, violations=["prompt_injection"]
            )
            return reply

        try:
            result = self.client.complete_json(
                messages=self._messages_for_model(text),
                system=self.system_prompt,
            )
        except Exception as exc:  # noqa: BLE001 - surface as soft fallback
            self._system(f"model error: {exc}")
            result = None

        if not isinstance(result, dict):
            reply = (
                "Sorry, I didn't quite catch that. Could you rephrase?\n"
                f"You can also email {CONTACT_EMAIL} or call {CONTACT_PHONE}."
            )
            self._finish_turn(text, reply, Outcome.FALLBACK)
            return reply

        return self._route(result, text)

    def _route(self, result: dict, text: str) -> str:
        """Turn the model's JSON decision into an action and a reply."""
        intent = str(result.get("intent", "")).lower()
        action = str(result.get("action", "")).lower()
        reply = str(result.get("reply", "")).strip() or (
            "Could you tell me a little more about what you need?"
        )

        if intent not in VALID_INTENTS:
            intent = "unknown"
        if action not in VALID_ACTIONS:
            action = "answer"

        # Lead / escalation flows take over the next few turns.
        if action == "start_lead":
            return self._start_collection("lead", LEAD_FIELDS, text, reply)
        if action == "escalate":
            self.pending_query = text
            # If we already have the visitor's name + email, don't ask again.
            if self.known_contact.get("name") and self.known_contact.get("email"):
                return self._escalate_known(text)
            return self._start_collection("escalation", ESCALATION_FIELDS, text, reply)

        if action == "pricing":
            outcome = Outcome.PRICING_REFERRAL
        elif action == "careers":
            outcome = Outcome.CAREERS_REFERRAL
        elif action == "navigate":
            reply, outcome = self._apply_navigation(reply, result.get("navigate_url"))
        else:
            outcome = Outcome.ANSWERED

        # Final safety net: sanitize the reply before it reaches the visitor.
        # The model is asked to follow the rules; this guarantees the minimum
        # even when it slips.
        guard = guardrails.apply(reply, action)
        if guard.violations:
            self._system(f"guardrail: {', '.join(guard.violations)}")
        reply = guard.reply

        self._finish_turn(text, reply, outcome, violations=guard.violations)
        return reply

    def _messages_for_model(self, text: str) -> list[dict[str, str]]:
        """Recent history plus the new message, trimmed to control tokens."""
        messages = list(self.history[-MAX_HISTORY_MESSAGES:])
        messages.append({"role": "user", "content": text})
        return messages

    # ------------------------------------------------------------------
    # Lead / escalation collection
    # ------------------------------------------------------------------
    def _start_collection(
        self, kind: str, fields: list[str], text: str, lead_in: str
    ) -> str:
        self.collector = LeadCollector(
            self.client, required_fields=fields, kind=kind, initial_text=text
        )

        # If the first message already contained everything, finish right away.
        if self.collector.is_complete():
            final_reply, outcome = self._complete_collection()
            self._finish_turn(text, final_reply, outcome)
            return final_reply

        intro = (lead_in or "").strip()
        # Sanitize the model's lead-in line too (e.g. if it quoted a price).
        if intro:
            intro = guardrails.apply(intro, "answer").reply.strip()
        prompt = self.collector.start_prompt()
        reply = f"{intro}\n\n{prompt}" if intro else prompt
        self._finish_turn(text, reply)
        return reply

    def _handle_collection(self, text: str) -> str:
        reply, done = self.collector.submit(text)  # type: ignore[union-attr]
        if done:
            final_reply, outcome = self._complete_collection()
            self._finish_turn(text, final_reply, outcome)
            return final_reply
        self._finish_turn(text, reply)
        return reply

    def _complete_collection(self) -> tuple[str, Outcome]:
        """Send the collected data and build the confirmation message."""
        collector = self.collector
        data = dict(collector.data) if collector else {}
        kind = collector.kind if collector else "lead"
        transcript = self._transcript()
        self.collector = None

        if kind == "escalation":
            delivery = self.email.send_escalation(
                contact=data, query=self.pending_query, transcript=transcript
            )
            self._system(
                f"escalation delivery={delivery['status']} to={delivery['to']}"
            )
            self.pending_query = ""
            name = data.get("name", "")
            email = data.get("email", "")
            reply = (
                f"Thank you, {name}. I've forwarded your query to the UrbanFix team. "
                f"You will receive an email regarding your query soon at {email}.\n\n"
                f"For anything urgent, email {CONTACT_EMAIL} or call {CONTACT_PHONE}."
            )
            return reply, Outcome.ESCALATED

        delivery = self.email.send_lead(lead=data, transcript=transcript)
        self._system(f"lead delivery={delivery['status']} to={delivery['to']}")
        self.known_contact = {
            key: data[key] for key in ("name", "phone", "email") if data.get(key)
        }
        name = data.get("name", "")
        email = data.get("email", "")
        reply = (
            f"Thank you, {name}. I've shared your details with the UrbanFix team, "
            f"and they will reach out to you at {email} shortly.\n\n"
            f"For anything urgent, email {CONTACT_EMAIL} or call {CONTACT_PHONE}."
        )
        return reply, Outcome.LEAD_CAPTURED

    def _escalate_known(self, text: str) -> str:
        """Escalate using contact details already captured earlier in the session."""
        name = self.known_contact.get("name", "")
        email = self.known_contact.get("email", "")
        delivery = self.email.send_escalation(
            contact={"name": name, "email": email},
            query=text,
            transcript=self._transcript(),
        )
        self._system(f"escalation delivery={delivery['status']} to={delivery['to']}")
        reply = (
            f"Thanks, {name}. I'll forward this to the UrbanFix team using the "
            f"details you already shared. You'll receive an email at {email} soon.\n\n"
            f"For anything urgent, email {CONTACT_EMAIL} or call {CONTACT_PHONE}."
        )
        self._finish_turn(text, reply, Outcome.ESCALATED)
        return reply

    # ------------------------------------------------------------------
    # Navigation helper
    # ------------------------------------------------------------------
    def _apply_navigation(self, reply: str, url: Optional[str]) -> tuple[str, Outcome]:
        """Attach a full URL for navigation answers and pick the outcome."""
        if not url:
            return reply, Outcome.ANSWERED
        full_url = url_for(str(url).strip())
        if full_url.rstrip("/") not in reply:
            reply = f"{reply}\n\n{full_url}"
        return reply, Outcome.NAVIGATED

    # ------------------------------------------------------------------
    # Logging / utilities
    # ------------------------------------------------------------------
    def _finish_turn(
        self,
        user_text: str,
        reply: str,
        outcome: Optional[Outcome] = None,
        violations: Optional[list[str]] = None,
    ) -> None:
        """Store the turn for context, log it, and count the outcome once."""
        self.history.append({"role": "user", "content": user_text})
        self.history.append({"role": "assistant", "content": reply})
        self._log("user", user_text)
        self._log(
            "assistant",
            reply,
            outcome.value if outcome else None,
            extra={"guardrails": violations} if violations else None,
        )
        if outcome is not None:
            self.metrics.record(outcome)

    def _transcript(self) -> str:
        """A short readable transcript to include in the email."""
        lines: list[str] = []
        for message in self.history[-12:]:
            speaker = "Visitor" if message["role"] == "user" else "Urban Assist"
            lines.append(f"{speaker}: {message['content']}")
        return "\n".join(lines)

    def _log(
        self,
        role: str,
        content: str,
        outcome: Optional[str] = None,
        extra: Optional[dict] = None,
    ) -> None:
        record = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "session_id": self.session_id,
            "role": role,
            # Mask PII in logs; real lead data lives in leads/escalations files.
            "content": guardrails.redact_pii(content),
        }
        if outcome:
            record["outcome"] = outcome
        if extra:
            record.update(extra)
        try:
            with CHAT_LOG_FILE.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            pass

    @staticmethod
    def _system(message: str) -> None:
        """Diagnostic line for the intern (not shown as bot dialogue)."""
        print(f"[system] {message}")
