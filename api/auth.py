"""Optional shared-secret auth for the chat API.

The website's Next.js proxy sends ``X-API-Token``. If ``CHAT_API_TOKEN`` is set,
the bot accepts only that token; if it is empty (local dev), auth is disabled.
"""

from __future__ import annotations

import secrets
from typing import Optional


def is_authorized(provided: Optional[str], expected: str) -> bool:
    """True when auth is disabled (no expected token) or the token matches."""
    if not expected:
        return True
    if not provided:
        return False
    return secrets.compare_digest(provided, expected)
