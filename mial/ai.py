"""Optional AI pass-through (OpenAI-compatible endpoints, BYOK)."""

from __future__ import annotations

import logging
from typing import Any

from openai import OpenAI

from .config import ConfigStore, SettingsError

logger = logging.getLogger(__name__)


class AIError(RuntimeError):
    pass


def _messages(messages: Any) -> list[dict[str, str]]:
    if not isinstance(messages, list) or not messages:
        raise AIError("messages must be a non-empty list")
    cleaned: list[dict[str, str]] = []
    for item in messages:
        if not isinstance(item, dict):
            raise AIError("each message must be an object")
        role = item.get("role")
        content = item.get("content")
        if role not in ("system", "user", "assistant") or not isinstance(content, str) or not content:
            raise AIError("each message needs role (system/user/assistant) and non-empty content")
        cleaned.append({"role": role, "content": content})
    return cleaned


def chat_completion(
    config: ConfigStore,
    agent_type: str,
    messages: Any,
    *,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> str:
    """Send a chat completion request to the configured provider."""
    cleaned = _messages(messages)
    try:
        provider = config.ai_settings(agent_type)
    except SettingsError as exc:
        raise AIError(str(exc)) from exc

    api_url = (provider.get("api_url") or "").strip()
    model = (provider.get("model") or "").strip()
    if not api_url or not model:
        raise AIError(
            f"AI configuration ({agent_type}) incomplete. Check Advanced Options or instance/config.json."
        )
    if not (api_url.startswith("http://") or api_url.startswith("https://")):
        raise AIError("API URL must start with http:// or https://")

    key = provider.get("api_key") or "not-needed"
    temp = provider["temperature"] if temperature is None else float(temperature)
    temp = max(0.0, min(2.0, temp))
    tokens = provider["max_tokens"] if max_tokens is None else int(max_tokens)
    tokens = max(50, min(16000, tokens))

    try:
        client = OpenAI(api_key=key, base_url=api_url, timeout=120.0)
        response = client.chat.completions.create(
            model=model,
            messages=cleaned,
            temperature=temp,
            max_tokens=tokens,
        )
    except Exception as exc:  # openai raises many transport/HTTP errors
        logger.warning("AI request failed (%s): %s", agent_type, exc)
        raise AIError(f"Error in AI request: {exc}") from exc

    if not response.choices:
        raise AIError("AI provider returned no choices")
    return response.choices[0].message.content or ""
