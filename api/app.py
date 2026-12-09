"""FastAPI HTTP layer for Urban Assist.

Wraps the terminal bot in a small JSON API so a website chat widget can talk to
it. Session state is isolated per conversation and expires by TTL. Storage can
be in-process (default) or Redis (for multiple instances), selected with
``SESSION_BACKEND``.

Run locally:
    python -m uvicorn api.app:app --reload --port 8000

Endpoints:
    GET  /health                      service status
    POST /chat                        {session_id?, message} -> {session_id, reply}
    GET  /session/{id}/metrics        that session's metric summary
    POST /session/{id}/reset          forget a session
"""

from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from api.auth import is_authorized
from api.rate_limit import build_rate_limiter, client_ip_from
from api.session_backend import SessionBusyError, build_backend
from bot import UrbanAssistBot
from config import (
    API_AUTH_TOKEN,
    CORS_ORIGINS,
    GROQ_MODEL,
    IP_RATE_LIMIT_MAX,
    IP_RATE_LIMIT_WINDOW_SECONDS,
    MAX_MESSAGE_CHARS,
    RATE_LIMIT_PER_MINUTE,
    SESSION_BACKEND,
    validate,
)

logger = logging.getLogger("urban_assist.api")

# In-memory or Redis backed, depending on SESSION_BACKEND.
backend = build_backend(UrbanAssistBot)

# Protects the model from message bursts from a single session (30/min).
limiter = build_rate_limiter(RATE_LIMIT_PER_MINUTE, 60, "session")

# Coarse per-IP limit (default: 30 messages per 3 hours), even across sessions.
ip_limiter = build_rate_limiter(
    IP_RATE_LIMIT_MAX, IP_RATE_LIMIT_WINDOW_SECONDS, "ip"
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Fail fast at startup if configuration (e.g. the API key) is missing."""
    validate()
    logger.info(
        "Urban Assist API starting (model=%s, sessions=%s)", GROQ_MODEL, SESSION_BACKEND
    )
    yield
    logger.info("Urban Assist API stopping")


app = FastAPI(title="Urban Assist API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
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
    backend: str
    active_sessions: int


@app.get("/", include_in_schema=False)
def root() -> dict:
    return {"service": "Urban Assist API", "docs": "/docs", "health": "/health"}


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        model=GROQ_MODEL,
        backend=SESSION_BACKEND,
        active_sessions=backend.active_count(),
    )


@app.post("/chat", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    http_request: Request,
    x_api_token: Optional[str] = Header(default=None, alias="X-API-Token"),
) -> ChatResponse:
    """Handle one visitor message for a session (created on first call)."""
    if not is_authorized(x_api_token, API_AUTH_TOKEN):
        raise HTTPException(status_code=401, detail="Unauthorized")

    message = request.message.strip()
    if not message:
        raise HTTPException(
            status_code=400, detail="message must not be empty or whitespace"
        )

    # Coarse per-IP cap before we do any work (30 messages / 3 hours by default).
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

    # Resolve the session id up front so the burst limiter can key on it.
    session_id = request.session_id or uuid.uuid4().hex

    if not limiter.allow(session_id):
        raise HTTPException(
            status_code=429,
            detail="Too many messages. Please wait a moment and try again.",
        )

    try:
        session_id, reply = backend.handle(session_id, message)
    except SessionBusyError:
        raise HTTPException(
            status_code=429,
            detail="This chat is busy. Please try again in a moment.",
        )
    except Exception:  # noqa: BLE001 - map any failure to a clean 500
        logger.exception("chat handling failed for session %s", session_id)
        raise HTTPException(
            status_code=500, detail="The assistant hit an error. Please try again."
        )

    return ChatResponse(session_id=session_id, reply=reply)


@app.get("/session/{session_id}/metrics")
def session_metrics(session_id: str) -> dict:
    """Return the metric summary for a live session."""
    summary = backend.metrics(session_id)
    if summary is None:
        raise HTTPException(status_code=404, detail="Session not found or expired.")
    return summary


@app.post("/session/{session_id}/reset")
def reset_session(session_id: str) -> dict:
    """Forget a session immediately (new conversation)."""
    backend.reset(session_id)
    limiter.reset(session_id)
    return {"status": "reset", "session_id": session_id}
