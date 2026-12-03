"""Small, focused wrapper around the Groq SDK.

The bot only needs one thing from the model: a JSON object it can act on. This
wraps the call, forces JSON mode, and repairs the occasional reply that arrives
wrapped in prose or code fences. Keeping it separate means the rest of the code
never touches the Groq SDK directly.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from groq import Groq

from config import GROQ_API_KEY, GROQ_MODEL


class GroqClient:
    """Handles authentication, the model name and JSON parsing."""

    def __init__(self, api_key: str = GROQ_API_KEY, model: str = GROQ_MODEL) -> None:
        if not api_key:
            raise RuntimeError(
                "GROQ_API_KEY is missing. Add it to .env before starting the bot."
            )
        self._client = Groq(api_key=api_key)
        self.model = model

    def complete_json(
        self,
        messages: list[dict[str, str]],
        system: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: int = 800,
    ) -> Optional[dict[str, Any]]:
        """Send a chat request and return the parsed JSON object.

        Returns ``None`` when the model does not produce valid JSON, so callers
        can treat it as a fallback instead of crashing. Network/auth errors are
        re-raised for the caller to log and handle.
        """
        payload: list[dict[str, str]] = []
        if system:
            payload.append({"role": "system", "content": system})
        payload.extend(messages)

        response = self._client.chat.completions.create(
            model=self.model,
            messages=payload,
            response_format={"type": "json_object"},
            temperature=temperature,
            max_tokens=max_tokens,
        )
        raw = response.choices[0].message.content or ""
        return self._parse_json(raw)

    @staticmethod
    def _parse_json(raw: str) -> Optional[dict[str, Any]]:
        """Parse JSON, tolerating surrounding text or ```json fences."""
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(0))
                except json.JSONDecodeError:
                    return None
        return None
