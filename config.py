"""Central configuration for the Urban Assist terminal bot.

Every tunable value and secret lives here so the rest of the code never
hard-codes contact details, model names or file paths. That makes handover
simple: change a value in .env and the whole bot follows.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

# Project root, so log files land next to the code no matter where the
# terminal is started from.
BASE_DIR = Path(__file__).resolve().parent

# Load variables from the .env next to this file. Passing the path explicitly
# means the bot works even if it is launched from another folder, and
# override=True ensures this project's key wins over any stale system-wide
# GROQ_API_KEY.
load_dotenv(BASE_DIR / ".env", override=True)

# ---------------------------------------------------------------------------
# Public UrbanFix details. These are reused in replies, guardrails and emails.
# Keeping them in one place means a phone number change is a one-line edit.
# ---------------------------------------------------------------------------
COMPANY_NAME = "UrbanFix IT Services LLP"
WEBSITE = "https://www.theurbanfix.com"
CONTACT_EMAIL = os.getenv("URBANFIX_EMAIL", "urbanfixd@gmail.com").strip()
# Internal inbox that receives lead/escalation notifications. Defaults to the
# public contact email, but during development it can point to a test/intern
# inbox without changing the email that visitors are shown.
LEAD_EMAIL = os.getenv("LEAD_NOTIFICATION_EMAIL", CONTACT_EMAIL).strip()
CONTACT_PHONE = "+91 6357510335"
WHATSAPP_URL = "https://wa.me/916357510335"
LINKEDIN_URL = (
    "https://www.linkedin.com/company/urbanfixed/posts/?feedView=all"
)

# ---------------------------------------------------------------------------
# Company identity values that must never be accepted as a *visitor's own* lead
# details. This blocks internal/test submissions and simple spoofing (e.g. using
# the company phone/email or the founder's name as a lead). Adjust the name list
# if it becomes too strict.
# ---------------------------------------------------------------------------
COMPANY_EMAIL_ADDRESSES = {CONTACT_EMAIL.lower(), LEAD_EMAIL.lower()}
_website_host = urlparse(WEBSITE).hostname or "theurbanfix.com"
# e.g. "www.theurbanfix.com" -> "theurbanfix.com"
COMPANY_EMAIL_DOMAIN = (
    _website_host[4:] if _website_host.startswith("www.") else _website_host
)
# Last 10 digits so "+91 6357510335" and "6357510335" are treated the same.
COMPANY_PHONE_LAST10 = "".join(ch for ch in CONTACT_PHONE if ch.isdigit())[-10:]
RESERVED_LEAD_NAMES = {"jay patel"}

# ---------------------------------------------------------------------------
# Groq settings. The model is configurable so it can be swapped without code
# changes if the account's available models change.
# ---------------------------------------------------------------------------
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()

# ---------------------------------------------------------------------------
# Local files used as the chat log and as a fallback "outbox" when SMTP is
# not configured. JSONL = one JSON object per line, easy to inspect/append.
# ---------------------------------------------------------------------------
def _resolve_log_path(env_name: str, default_name: str) -> Path:
    """Allow tests/eval to redirect output files via environment variables.

    Defaults to a file next to the code. The evaluation runner points these at
    a temporary folder so test leads never mix with real captured leads.
    """
    override = os.getenv(env_name)
    return Path(override) if override else BASE_DIR / default_name


CHAT_LOG_FILE = _resolve_log_path("URBAN_ASSIST_CHAT_LOG", "chat_logs.jsonl")
LEADS_FILE = _resolve_log_path("URBAN_ASSIST_LEADS_LOG", "leads.jsonl")
ESCALATIONS_FILE = _resolve_log_path(
    "URBAN_ASSIST_ESCALATIONS_LOG", "escalations.jsonl"
)

# How many previous chat messages are sent to the model each turn. Keeping a
# small window controls token cost and keeps responses focused.
MAX_HISTORY_MESSAGES = 12

# ---------------------------------------------------------------------------
# Web API settings (used by api/app.py). Kept here so deployment can tune
# behaviour with environment variables instead of editing code.
# ---------------------------------------------------------------------------
# A session expires after this much inactivity (seconds)...
SESSION_IDLE_TTL_SECONDS = int(os.getenv("SESSION_IDLE_TTL_SECONDS", "1800"))
# ...or after this absolute lifetime (seconds), whichever comes first.
SESSION_MAX_TTL_SECONDS = int(os.getenv("SESSION_MAX_TTL_SECONDS", "86400"))
# Hard cap on an incoming message length to avoid abuse / huge prompts.
MAX_MESSAGE_CHARS = int(os.getenv("MAX_MESSAGE_CHARS", "2000"))
# Simple per-session request limit (sliding 60-second window) - a burst guard.
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "30"))
# Coarse per-IP limit: at most N messages per IP within the rolling window
# (default 30 messages per 3 hours).
IP_RATE_LIMIT_MAX = int(os.getenv("IP_RATE_LIMIT_MAX", "30"))
IP_RATE_LIMIT_WINDOW_SECONDS = int(
    os.getenv("IP_RATE_LIMIT_WINDOW_SECONDS", "10800")
)

# ---------------------------------------------------------------------------
# Session storage backend.
#   "memory" -> per-process store (fine for one instance / local dev)
#   "redis"  -> shared store across instances (needed when scaling on AWS)
# Only serializable session state is stored; the bot is rebuilt per request.
# ---------------------------------------------------------------------------
SESSION_BACKEND = os.getenv("SESSION_BACKEND", "memory").strip().lower()
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0").strip()
REDIS_PREFIX = os.getenv("REDIS_PREFIX", "urbanassist:sess:").strip()

# Upstash REST credentials (used when SESSION_BACKEND=upstash). These are the
# same values the website uses; no rediss:// URL is required.
UPSTASH_REDIS_REST_URL = os.getenv("UPSTASH_REDIS_REST_URL", "").strip()
UPSTASH_REDIS_REST_TOKEN = os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip()

# Shared secret the website proxy must send in the X-API-Token header. Empty
# means "disabled" (local dev). In production, set CHAT_API_TOKEN so only our
# proxy - not arbitrary callers - can use the API.
API_AUTH_TOKEN = os.getenv("CHAT_API_TOKEN", "").strip()

# Rate-limit storage. Blank means "follow SESSION_BACKEND", so enabling Redis
# for sessions also makes the limits shared across instances.
_rate_backend_override = os.getenv("RATE_LIMIT_BACKEND", "").strip().lower()
RATE_LIMIT_BACKEND = _rate_backend_override or SESSION_BACKEND
# Allowed browser origins for the widget. "*" is fine for local development;
# set the real site origin(s) in production.
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "*").split(",")
    if origin.strip()
]


@dataclass(frozen=True)
class SmtpConfig:
    """Holds SMTP credentials read from the environment.

    ``is_configured`` is the single check the email service uses to decide
    between sending real mail and queuing it locally.
    """

    host: str = os.getenv("SMTP_HOST", "").strip()
    port: int = int(os.getenv("SMTP_PORT", "587") or 587)
    user: str = os.getenv("SMTP_USER", "").strip()
    password: str = os.getenv("SMTP_PASSWORD", "")
    use_tls: bool = os.getenv("SMTP_USE_TLS", "true").lower() == "true"

    @property
    def is_configured(self) -> bool:
        """True only when the minimum SMTP fields are present."""
        return bool(self.host and self.user and self.password)


SMTP = SmtpConfig()


def validate() -> None:
    """Fail fast with a clear message when the API key is missing.

    Called at startup so the intern sees a helpful hint instead of a confusing
    Groq authentication error deep inside the first request.
    """
    if not GROQ_API_KEY:
        raise RuntimeError(
            "GROQ_API_KEY is not set. Copy .env.example to .env and add your key."
        )
