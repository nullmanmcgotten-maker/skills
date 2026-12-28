"""Small OpenAI-compatible provider adapter for general Telegram tasks."""

import os
from typing import Any

import httpx
import yaml

from app_config import resource_path
from provider_utils import provider_error_message


class AgentError(RuntimeError):
    """An error that is safe to show to the Telegram user."""


def _provider_configs() -> dict[str, dict[str, str]]:
    """Build provider choices from the existing providers.yaml file."""
    stages = yaml.safe_load(resource_path("providers.yaml").read_text()) or {}
    providers: dict[str, dict[str, str]] = {}
    for stage in stages.values():
        key_env = stage["api_key_env"]
        name = key_env.removesuffix("_API_KEY").lower()
        providers.setdefault(
            name,
            {
                "key_env": key_env,
                "base_url": stage["base_url"].rstrip("/"),
                "model": stage["model"],
            },
        )
    return providers


def run_agent(prompt: str, provider: str | None = None, model: str | None = None) -> dict[str, Any]:
    """Run one general AI prompt and return the text plus provider metadata.

    ``AI_PROVIDER`` can be set to google, mistral, openrouter, or groq.  The
    default, ``auto``, uses the first provider with an API key configured.
    """
    if not prompt or not prompt.strip():
        raise AgentError("Enter a task after /agent.")

    providers = _provider_configs()
    selected = (provider or os.environ.get("AI_PROVIDER") or "auto").strip().lower()
    if selected == "auto":
        selected = next(
            (name for name, config in providers.items() if os.environ.get(config["key_env"], "").strip()),
            "",
        )
        if not selected:
            keys = ", ".join(config["key_env"] for config in providers.values())
            raise AgentError(f"No AI provider is configured. Add one of these keys to .env: {keys}.")

    if selected not in providers:
        choices = ", ".join(["auto", *providers])
        raise AgentError(f"Unknown AI provider '{selected}'. Choose: {choices}.")

    config = providers[selected]
    api_key = os.environ.get(config["key_env"], "").strip()
    if not api_key:
        raise AgentError(f"Missing {config['key_env']}. Add it to .env or choose another provider.")

    selected_model = model or os.environ.get("AI_MODEL", "").strip() or config["model"]
    try:
        response = httpx.post(
            f"{config['base_url']}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": selected_model,
                "messages": [{"role": "user", "content": prompt.strip()}],
                "temperature": 0.2,
            },
            timeout=120,
        )
        response.raise_for_status()
        output = response.json()["choices"][0]["message"]["content"]
    except httpx.HTTPStatusError as exc:
        detail = provider_error_message(exc.response)
        raise AgentError(
            f"The {selected} provider request failed (HTTP {exc.response.status_code}): {detail}"
        ) from exc
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise AgentError(f"The {selected} provider request failed: {exc}") from exc

    if not isinstance(output, str) or not output.strip():
        raise AgentError(f"The {selected} provider returned an empty response.")

    return {"provider": selected, "model": selected_model, "output": output.strip()}
