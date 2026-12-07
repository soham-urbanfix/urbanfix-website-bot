"""Delivers leads and escalations to the UrbanFix inbox.

If SMTP credentials are present in .env the message is emailed for real.
Otherwise (the default for this MVP) the message is appended to a local .jsonl
"outbox" so nothing is lost and the intern can inspect it. Either way the
record is archived locally, which also gives the team a simple audit trail.
"""

from __future__ import annotations

import json
import smtplib
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Optional

from config import (
    COMPANY_NAME,
    ESCALATIONS_FILE,
    LEAD_EMAIL,
    LEADS_FILE,
    SMTP,
    SmtpConfig,
)


class EmailService:
    """Sends (or queues) lead and escalation emails to UrbanFix."""

    def __init__(self, smtp: SmtpConfig = SMTP) -> None:
        self.smtp = smtp

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------
    def send_lead(self, lead: dict, transcript: str = "") -> dict:
        """Email a qualified lead (name, phone, email, subject)."""
        subject = f"[Urban Assist] New lead: {lead.get('name', 'Unknown')}"
        body = self._format(
            title="New lead captured by Urban Assist",
            rows=[
                ("Name", lead.get("name")),
                ("Phone", lead.get("phone")),
                ("Email", lead.get("email")),
                ("Subject / work", lead.get("subject")),
            ],
            transcript=transcript,
        )
        return self._deliver(subject, body, LEADS_FILE, {"type": "lead", **lead})

    def send_test(self) -> dict:
        """Send a test email so SMTP can be verified before launch.

        Returns a status dict. ``queued_local`` means SMTP is not configured;
        ``sent`` means the mailbox accepted it; ``error_queued: ...`` means the
        send failed (details included).
        """
        body = (
            "This is a test email from Urban Assist.\n\n"
            f"If you received this, SMTP is configured correctly.\n"
            f"Recipient: {LEAD_EMAIL}\n"
        )
        status = self._send_email("[Urban Assist] SMTP test", body)
        return {"status": status, "to": LEAD_EMAIL}

    def send_escalation(
        self, contact: dict, query: str = "", transcript: str = ""
    ) -> dict:
        """Forward a query the bot could not solve to the team."""
        subject = f"[Urban Assist] Escalation: {contact.get('name', 'Visitor')}"
        body = self._format(
            title="Query escalated to the team",
            rows=[
                ("Name", contact.get("name")),
                ("Email", contact.get("email")),
                ("Visitor query", query),
            ],
            transcript=transcript,
        )
        return self._deliver(
            subject, body, ESCALATIONS_FILE, {"type": "escalation", **contact}
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _format(
        self, title: str, rows: list[tuple[str, Optional[str]]], transcript: str
    ) -> str:
        """Build a plain-text email body with a tidy field list."""
        lines = [title, "=" * len(title), ""]
        for label, value in rows:
            lines.append(f"{label}: {value or '-'}")
        lines += [
            "",
            f"Received: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Company: {COMPANY_NAME}",
            "",
        ]
        if transcript:
            lines += ["--- Conversation transcript ---", transcript]
        return "\n".join(lines)

    def _deliver(
        self, subject: str, body: str, archive_path: Path, record: dict
    ) -> dict:
        """Send if possible, always archive, and report what happened."""
        status = self._send_email(subject, body)
        archived = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            # Named email_subject so it never clashes with a lead's own
            # "subject" (the work they want to discuss).
            "email_subject": subject,
            "to": LEAD_EMAIL,
            "delivery": status,
            **record,
        }
        self._archive(archive_path, archived)
        return {"status": status, "to": LEAD_EMAIL}

    def _send_email(self, subject: str, body: str) -> str:
        """Return a status string describing how the email was handled."""
        if not self.smtp.is_configured:
            return "queued_local"

        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = self.smtp.user
        message["To"] = LEAD_EMAIL
        message.set_content(body)

        try:
            with smtplib.SMTP(self.smtp.host, self.smtp.port, timeout=20) as server:
                if self.smtp.use_tls:
                    server.starttls()
                server.login(self.smtp.user, self.smtp.password)
                server.send_message(message)
            return "sent"
        except Exception as exc:  # noqa: BLE001 - never let email break the chat
            return f"error_queued: {exc}"

    @staticmethod
    def _archive(path: Path, record: dict) -> None:
        """Append one JSON line to the local outbox/audit file."""
        try:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            # Archiving must never crash the conversation.
            pass
