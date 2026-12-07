"""FastAPI HTTP layer for Urban Assist.

Wraps the terminal bot in a small JSON API so a website chat widget can talk to
it. Each browser session gets its own bot instance held in a TTL session store,
so conversations are isolated and memory expires automatically.

Run locally:
    uvicorn api.app:app --reload --port 8000

Endpoints:
    GET  /health                      service status
    POST /chat                        {session_id?, message} -> {session_id, reply}
    GET  /session/{id}/metrics        that session's metric summary
    POST /session/{id}/reset          forget a session
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from api.rate_limit import RateLimiter, client_ip_from
from api.session_store import SessionStore
from bot import UrbanAssistBot
from config import (
    CORS_ORIGINS,
    GROQ_MODEL,
    IP_RATE_LIMIT_MAX,
    IP_RATE_LIMIT_WINDOW_SECONDS,
    MAX_MESSAGE_CHARS,
    RATE_LIMIT_PER_MINUTE,
    SESSION_IDLE_TTL_SECONDS,
    SESSION_MAX_TTL_SECONDS,
    validate,
)

logger = logging.getLogger("urban_assist.api")

# One shared store; the factory builds a fresh bot per session.
store = SessionStore(
    factory=UrbanAssistBot,
    idle_ttl=SESSION_IDLE_TTL_SECONDS,
    max_ttl=SESSION_MAX_TTL_SECONDS,
)

# Protects the model from message bursts from a single session (30/min).
limiter = RateLimiter(RATE_LIMIT_PER_MINUTE, window_seconds=60)

# Coarse per-IP limit (default: 30 messages per 3 hours), even across sessions.
ip_limiter = RateLimiter(IP_RATE_LIMIT_MAX, window_seconds=IP_RATE_LIMIT_WINDOW_SECONDS)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Fail fast at startup if configuration (e.g. the API key) is missing."""
    validate()
    logger.info("Urban Assist API starting (model=%s)", GROQ_MODEL)
    yield
    logger.info("Urban Assist API stopping")


app = FastAPI(title="Urban Assist API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    # Allowed browser origins for the future widget. "*" is fine for local dev;
    # set the real site origin(s) via CORS_ORIGINS in production.
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    session_id: Optional[str] = None
    message: str = Field(..., min_length=1, max_length=MAX_MESSAGE_CHARS)


class ChatResponse(BaseModel):
    session_id: str
    reply: str


class HealthResponse(BaseModel):
    status: str
    model: str
    active_sessions: int


@app.get("/", include_in_schema=False)
def root() -> dict:
    return {"service": "Urban Assist API", "docs": "/docs", "health": "/health"}


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(
        status="ok", model=GROQ_MODEL, active_sessions=store.active_count()
    )


@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, http_request: Request) -> ChatResponse:
    """Handle one visitor message for a session (created on first call)."""
    message = request.message.strip()
    if not message:
        raise HTTPException(
            status_code=400, detail="message must not be empty or whitespace"
        )

    # Coarse per-IP cap before we create a bot (30 messages / 3 hours by default).
    client_ip = client_ip_from(
        http_request.headers,
        http_request.client.host if http_request.client else None,
    )
    if not ip_limiter.allow(client_ip):
        raise HTTPException(
            status_code=429,
            detail=(
                f"You've reached the chat limit ({IP_RATE_LIMIT_MAX} messages). "
                "Please try again later."
            ),
        )

    session_id, entry = store.get_or_create(request.session_id)

    if not limiter.allow(session_id):
        raise HTTPException(
            status_code=429,
            detail="Too many messages. Please wait a moment and try again.",
        )

    try:
        # The per-session lock prevents two simultaneous turns on one bot.
        with entry.lock:
            reply = entry.value.handle(message)
    except Exception:  # noqa: BLE001 - map any failure to a clean 500
        logger.exception("chat handling failed for session %s", session_id)
        raise HTTPException(
            status_code=500, detail="The assistant hit an error. Please try again."
        )

    return ChatResponse(session_id=session_id, reply=reply)


@app.get("/session/{session_id}/metrics")
def session_metrics(session_id: str) -> dict:
    """Return the metric summary for a live session."""
    entry = store.get(session_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Session not found or expired.")
    return entry.value.metrics.summary()


@app.post("/session/{session_id}/reset")
def reset_session(session_id: str) -> dict:
    """Forget a session immediately (new conversation)."""
    store.reset(session_id)
    limiter.reset(session_id)
    return {"status": "reset", "session_id": session_id}
