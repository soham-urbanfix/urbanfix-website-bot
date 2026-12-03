"""Small, focused wrapper around the Groq SDK.

The bot only needs one thing from the model: a JSON object it can act on. This
wraps the call, forces JSON mode, retries when the model fails to produce valid
JSON, and - if a retry still fails - salvages the model's plain-text answer so
the visitor never gets an empty "I didn't catch that" for a valid question.

`openai/gpt-oss-120b` occasionally fails Groq's strict JSON validation (error
`json_validate_failed`) because reasoning tokens eat into the output budget.
We lower reasoning effort, raise the token budget, retry with a stricter
instruction, and fall back to the `failed_generation` text when needed.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from groq import BadRequestError, Groq

from config import GROQ_API_KEY, GROQ_MODEL

# Extra instruction added on retries when JSON validation failed.
JSON_RETRY_INSTRUCTION = (
    "Your previous output was not valid JSON. Reply with ONLY one valid JSON "
    "object using the exact schema. No prose, no code fences. Keep the \"reply\" "
    "field under 70 words."
)


class GroqClient:
    """Handles authentication, the model name, retries and JSON parsing."""

    def __init__(
        self,
        api_key: str = GROQ_API_KEY,
        model: str = GROQ_MODEL,
        max_attempts: int = 3,
    ) -> None:
        if not api_key:
            raise RuntimeError(
                "GROQ_API_KEY is missing. Add it to .env before starting the bot."
            )
        self._client = Groq(api_key=api_key)
        self.model = model
        self.max_attempts = max_attempts

    def complete_json(
        self,
        messages: list[dict[str, str]],
        system: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> Optional[dict[str, Any]]:
        """Send a chat request and return the parsed JSON object.

        Retries on invalid/empty JSON and on Groq's `json_validate_failed`.
        Returns ``None`` only when every attempt fails without a salvageable
        answer, so callers can treat it as a soft fallback. Auth/network errors
        that are not validation errors are re-raised.
        """
        base: list[dict[str, str]] = []
        if system:
            base.append({"role": "system", "content": system})
        base.extend(messages)

        last_error: Optional[Exception] = None
        for attempt in range(self.max_attempts):
            payload = list(base)
            # On retries, push the model back to the exact JSON contract.
            if attempt > 0:
                payload.append({"role": "system", "content": JSON_RETRY_INSTRUCTION})

            try:
                response = self._client.chat.completions.create(
                    model=self.model,
                    messages=payload,
                    response_format={"type": "json_object"},
                    # Lower temperature on retries to reduce creative drift.
                    temperature=0.0 if attempt else temperature,
                    max_tokens=max_tokens,
                    **self._reasoning_kwargs(),
                )
            except BadRequestError as exc:
                last_error = exc
                # Groq includes the model's plain-text attempt; reuse it if we
                # can rather than failing the visitor's question.
                salvaged = self._salvage(exc)
                if salvaged is not None:
                    return salvaged
                continue
            except Exception:
                # Auth/network/rate errors: re-raise for bot.py to log.
                raise

            raw = response.choices[0].message.content or ""
            parsed = self._parse_json(raw)
            if parsed is not None:
                return parsed
            # Empty/invalid JSON without an exception -> retry.

        if last_error is not None:
            raise last_error
        return None

    def _reasoning_kwargs(self) -> dict[str, str]:
        """Lower reasoning effort for gpt-oss models only.

        Other models (e.g. qwen) do not accept this parameter, so we send it
        conditionally to avoid a 400.
        """
        if "gpt-oss" in self.model:
            return {"reasoning_effort": "low"}
        return {}

    # ------------------------------------------------------------------
    # Parsing / salvage helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_json(raw: str) -> Optional[dict[str, Any]]:
        """Parse JSON, tolerating surrounding text or ```json fences."""
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                    return parsed if isinstance(parsed, dict) else None
                except json.JSONDecodeError:
                    return None
        return None

    @classmethod
    def _salvage(cls, exc: BadRequestError) -> Optional[dict[str, Any]]:
        """Recover the model's answer from a `json_validate_failed` error.

        Groq puts the raw generation in ``error.failed_generation``. If it is a
        valid JSON object we use it directly; otherwise we wrap the plain text
        as a safe "answer" action.
        """
        body = getattr(exc, "body", None)
        failed = cls._extract_failed_generation(body)
        if not failed:
            return None

        parsed = cls._parse_json(failed)
        if parsed is not None:
            return parsed
        return cls._wrap_plain_answer(failed)

    @staticmethod
    def _extract_failed_generation(body: Any) -> Optional[str]:
        """Pull `failed_generation` out of dict or string error bodies."""
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                value = error.get("failed_generation")
                if isinstance(value, str) and value.strip():
                    return value
            return None
        text = body if isinstance(body, str) else str(body or "")
        match = re.search(r"'failed_generation':\s*'(.*?)'(?:,|\})", text, re.DOTALL)
        if match:
            return match.group(1)
        return None

    @staticmethod
    def _wrap_plain_answer(text: str) -> Optional[dict[str, Any]]:
        """Wrap a plain-text model answer in the bot's expected action shape."""
        cleaned = (text or "").strip()
        if not cleaned:
            return None
        return {
            "intent": "unknown",
            "action": "answer",
            "reply": cleaned,
            "navigate_url": None,
            "resolved": True,
            "needs_human": False,
        }
