"""Minimal Upstash Redis REST client.

Upstash exposes a REST API where a command is POSTed as a JSON array and the
response is ``{"result": ...}``. This avoids needing the ``rediss://`` URL and
lets us reuse the REST URL + token already configured for the website.

Uses only the standard library so the Lambda package needs no extra dependency.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional

_client: Optional["UpstashRestClient"] = None


class UpstashRestClient:
    def __init__(self, url: str, token: str, timeout: float = 10.0) -> None:
        if not url or not token:
            raise RuntimeError(
                "UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN are required."
            )
        self._url = url.rstrip("/")
        self._token = token
        self._timeout = timeout

    def execute(self, *args: Any) -> Any:
        """Run one Redis command and return its result."""
        payload = json.dumps([str(arg) for arg in args]).encode("utf-8")
        request = urllib.request.Request(
            self._url,
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Upstash HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Upstash connection error: {exc.reason}") from exc

        data = json.loads(body)
        if isinstance(data, dict):
            if data.get("error"):
                raise RuntimeError(f"Upstash error: {data['error']}")
            return data.get("result")
        return data


def get_upstash_client() -> UpstashRestClient:
    """Return a process-wide Upstash client, created on first use."""
    global _client
    if _client is None:
        from config import UPSTASH_REDIS_REST_TOKEN, UPSTASH_REDIS_REST_URL

        _client = UpstashRestClient(UPSTASH_REDIS_REST_URL, UPSTASH_REDIS_REST_TOKEN)
    return _client
