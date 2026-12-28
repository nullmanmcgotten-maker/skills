"""Helpers for turning provider HTTP errors into safe, useful messages."""

from typing import Any

import httpx


def provider_error_message(response: httpx.Response) -> str:
    """Extract an error message without exposing credentials or raw headers.

    Google sometimes wraps its error object in a top-level list, while other
    OpenAI-compatible providers return a normal object.
    """
    try:
        payload: Any = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"

    items = payload if isinstance(payload, list) else [payload]
    for item in items:
        if not isinstance(item, dict):
            continue
        error = item.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
        if isinstance(error, str) and error:
            return error
        if isinstance(item.get("message"), str) and item["message"]:
            return item["message"]
    return f"HTTP {response.status_code}"
