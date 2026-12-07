"""Verify SMTP configuration by sending one test email.

Fill the SMTP_* values in .env first, then run:

    python scripts/test_email.py

Status meanings:
    sent            -> the mailbox accepted the message
    queued_local    -> SMTP not configured (nothing was sent)
    error_queued:.. -> SMTP failed (reason included)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import LEAD_EMAIL, SMTP
from email_service import EmailService


def main() -> int:
    print("SMTP host :", SMTP.host or "(not set)")
    print("SMTP port :", SMTP.port)
    print("SMTP user :", SMTP.user or "(not set)")
    print("Recipient :", LEAD_EMAIL)

    if not SMTP.is_configured:
        print(
            "\nSMTP is not configured. Fill SMTP_HOST / SMTP_PORT / SMTP_USER / "
            "SMTP_PASSWORD in .env, then run this again."
        )
        return 1

    result = EmailService().send_test()
    print("\nResult:", result)

    if result["status"] == "sent":
        print("Success - check the inbox (and the spam folder).")
        return 0

    print("Not sent - see the status/message above.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
