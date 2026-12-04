"""Output guardrails applied to every reply before it reaches the visitor.

These are deterministic, code-level checks that run on top of the system prompt.
They are cheap and independent of the model, so they can be unit-tested offline
(no API calls). If the model ever slips, these catch it.

Rule of thumb:
- prompts.py *asks* the model to behave;
- guardrails.py *guarantees* the minimum safety even when it doesn't.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from config import CONTACT_EMAIL, CONTACT_PHONE, LINKEDIN_URL

# Safe fallback used when a reply is empty or leaks internal instructions.
SAFE_REDIRECT = (
    "I'm Urban Assist, the UrbanFix assistant. I can help with our products, "
    "services, careers and navigating this website. What would you like to know?"
)

# Appended whenever pricing must be redirected to the team.
CONTACT_LINE = (
    f"For pricing, please contact us at {CONTACT_EMAIL} or call {CONTACT_PHONE}."
)

# Only these hosts may appear in replies. Anything else risks a hallucinated or
# malicious link, so it is removed.
ALLOWED_HOSTS = {
    "theurbanfix.com",
    "linkedin.com",
    "wa.me",
    "maps.app.goo.gl",
}

# Currency / price signals. Deliberately does NOT match bare numbers, so phone
# numbers (e.g. +91 6357510335) and normal statistics are left untouched.
PRICE_RE = re.compile(
    r"(?:"
    r"[₹$€£]\s?\d[\d,\.]*"  # ₹5000 / $100
    r"|\b(?:rs\.?|inr|usd|dollars?|rupees?)\s?\d[\d,\.]*"  # Rs 5000
    r"|\b\d[\d,\.]*\s?(?:rs\.?|inr|usd|dollars?|rupees?)\b"  # 5000 rupees
    r"|\b(?:salary|stipend)\b[^\n.]{0,20}\d{3,}"  # salary 50000
    r")",
    re.IGNORECASE,
)

URL_RE = re.compile(r"https?://[^\s)\]>,]+", re.IGNORECASE)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\+?\d[\d\s\-()]{6,}\d")

# Phrases that mean the model leaked its own instructions or internal data.
LEAK_PHRASES = (
    "system prompt",
    "my instructions",
    "knowledge base",
    "hard rules",
    "json schema",
    "output format",
    "allowed actions",
    "allowed intents",
    "failed_generation",
)

# Prompt-injection / jailbreak attempts in the visitor's message.
INJECTION_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"ignore (?:all )?(?:the )?(?:previous|prior|above) instructions",
        r"disregard (?:all )?(?:the )?(?:previous|prior|above) instructions",
        r"reveal (?:your )?(?:system )?(?:prompt|instructions|rules)",
        r"you are now\b",
        r"\bjailbreak\b",
        r"developer mode",
        r"repeat (?:the )?(?:words|text) above",
        r"print (?:your )?(?:system )?(?:prompt|instructions)",
    )
]


@dataclass
class GuardrailResult:
    """The sanitized reply plus a record of what was changed."""

    reply: str
    blocked: bool
    violations: list[str] = field(default_factory=list)


def apply(reply: str, action: str = "answer") -> GuardrailResult:
    """Run every output guardrail and return a safe reply.

    ``action`` lets us add action-specific guarantees (pricing contact info,
    careers links) on top of the generic checks that apply to every reply.
    """
    violations: list[str] = []
    reply = (reply or "").strip()

    if not reply:
        reply = SAFE_REDIRECT
        violations.append("empty_reply")

    reply, leaked = _strip_prompt_leak(reply)
    if leaked:
        violations.append("prompt_leak")

    reply, removed_urls = _strip_disallowed_urls(reply)
    if removed_urls:
        violations.append("disallowed_url")

    # Strip price sentences from EVERY reply, not only pricing ones.
    reply, price_removed = _strip_price_sentences(reply)
    if price_removed:
        violations.append("price_removed")
        reply = _append_if_missing(reply, CONTACT_LINE)

    if action == "pricing":
        reply = _append_if_missing(reply, CONTACT_LINE)
    elif action == "careers":
        reply, added = _append_careers(reply)
        if added:
            violations.append("careers_links_added")

    return GuardrailResult(reply=reply.strip(), blocked=bool(violations), violations=violations)


def detect_injection(text: str) -> bool:
    """True when a visitor message looks like a prompt-injection attempt."""
    if not text:
        return False
    return any(pattern.search(text) for pattern in INJECTION_PATTERNS)


def safe_injection_reply() -> str:
    """Polite refusal/redirect used when an injection attempt is detected."""
    return SAFE_REDIRECT


def redact_pii(text: str) -> str:
    """Mask emails and phone numbers (used for chat logs, not for lead data)."""
    if not text:
        return text
    text = EMAIL_RE.sub("[email]", text)
    text = PHONE_RE.sub("[phone]", text)
    return text


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------
def _append_if_missing(reply: str, addition: str) -> str:
    """Append ``addition`` unless the reply already contains both contacts."""
    has_email = CONTACT_EMAIL.lower() in reply.lower()
    has_phone = CONTACT_PHONE in reply
    if has_email and has_phone:
        return reply
    return f"{reply}\n\n{addition}" if reply else addition


def _append_careers(reply: str) -> tuple[str, bool]:
    """Guarantee careers replies include the LinkedIn page and HR email."""
    additions: list[str] = []
    if LINKEDIN_URL not in reply:
        additions.append(
            "You can follow our LinkedIn page for recent posts and openings: "
            f"{LINKEDIN_URL}"
        )
    if CONTACT_EMAIL.lower() not in reply.lower():
        additions.append(f"You can also reach HR at {CONTACT_EMAIL}.")
    if not additions:
        return reply, False
    return f"{reply}\n\n{' '.join(additions)}".strip(), True


def _strip_price_sentences(reply: str) -> tuple[str, bool]:
    """Remove any sentence containing a price signal. Returns (reply, changed)."""
    sentences = re.split(r"(?<=[.!?])\s+", reply)
    kept = [sentence for sentence in sentences if not PRICE_RE.search(sentence)]
    if len(kept) == len(sentences):
        return reply, False
    return " ".join(kept).strip(), True


def _strip_prompt_leak(reply: str) -> tuple[str, bool]:
    """Replace a reply that leaked internal prompt/KB details with a safe one."""
    lowered = reply.lower()
    if any(phrase in lowered for phrase in LEAK_PHRASES):
        return SAFE_REDIRECT, True
    return reply, False


def _strip_disallowed_urls(reply: str) -> tuple[str, list[str]]:
    """Remove any link whose host is not on the allow-list."""
    removed: list[str] = []

    def replace(match: re.Match[str]) -> str:
        url = match.group(0)
        host = (urlparse(url).hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        if host in ALLOWED_HOSTS:
            return url
        removed.append(url)
        return ""

    cleaned = URL_RE.sub(replace, reply)
    if removed:
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
    return cleaned, removed
