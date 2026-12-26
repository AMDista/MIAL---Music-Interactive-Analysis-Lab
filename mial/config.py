"""MIAL configuration: user settings kept outside version control (instance/)."""

from __future__ import annotations

import json
import os
import os.path
import threading
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULTS_PATH = PROJECT_ROOT / "config" / "ai_models.json"

PROMPT_KEYS = (
    "piano_roll_analysis",
    "section_analysis",
    "comparison_analysis",
    "melodic_ai_quick",
    "general_ai_panel",
)
SETTING_KEYS = {
    "remoteApiUrl",
    "remoteApiKey",
    "remoteModel",
    "localApiUrl",
    "localApiKey",
    "localModel",
    "contextPhrases",
    "theme",
    "agent",
    "aiPrompts",
}
MAX_SETTING_CHARS = 20_000


class SettingsError(ValueError):
    """Invalid settings payload."""


def resolve_instance_dir() -> Path:
    raw = os.environ.get("MIAL_INSTANCE_DIR", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return PROJECT_ROOT / "instance"


def _valid_url(value: str) -> bool:
    return value == "" or (
        value.startswith("http://") or value.startswith("https://")
    )


class ConfigStore:
    """Loads defaults from config/ai_models.json and user overrides from instance/config.json."""

    def __init__(self, config_path: Path, defaults_path: Path = DEFAULTS_PATH):
        self.config_path = Path(config_path)
        self.defaults_path = Path(defaults_path)
        self._lock = threading.Lock()
        self.config_path.parent.mkdir(parents=True, exist_ok=True)

    # -- reading -------------------------------------------------------

    def _read_json(self, path: Path) -> dict[str, Any]:
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def defaults(self) -> dict[str, Any]:
        return self._read_json(self.defaults_path)

    def user(self) -> dict[str, Any]:
        return self._read_json(self.config_path)

    def merged(self) -> dict[str, Any]:
        defaults = self.defaults()
        user = self.user()
        merged: dict[str, Any] = {}

        for key, cfg_key in (
            ("remote", ("remoteApiUrl", "remoteApiKey", "remoteModel")),
            ("local", ("localApiUrl", "localApiKey", "localModel")),
        ):
            block = defaults.get(key, {}) if isinstance(defaults.get(key), dict) else {}
            merged[cfg_key[0]] = user.get(cfg_key[0], block.get("api_url", ""))
            merged[cfg_key[1]] = user.get(cfg_key[1], block.get("api_key", ""))
            merged[cfg_key[2]] = user.get(cfg_key[2], block.get("default_model", ""))

        context_phrases = defaults.get("context_phrases", [])
        if isinstance(context_phrases, list):
            context_phrases = "\n".join(str(item) for item in context_phrases)
        merged["contextPhrases"] = user.get("contextPhrases", context_phrases)
        merged["theme"] = user.get("theme", "dark")
        merged["agent"] = user.get("agent", "remote")

        prompts = defaults.get("prompts", {}) if isinstance(defaults.get("prompts"), dict) else {}
        user_prompts = user.get("aiPrompts", {}) if isinstance(user.get("aiPrompts"), dict) else {}
        merged["aiPrompts"] = {**prompts, **user_prompts}
        return merged

    def public_settings(self) -> dict[str, Any]:
        """Settings for the browser: API keys never leave the server."""
        merged = self.merged()
        remote_key = merged.pop("remoteApiKey", "")
        local_key = merged.pop("localApiKey", "")
        merged["remoteApiKey"] = ""
        merged["localApiKey"] = ""
        merged["remoteApiKeySet"] = bool(remote_key)
        merged["localApiKeySet"] = bool(local_key)
        return merged

    def get_prompts(self) -> dict[str, str]:
        merged = self.merged()
        return {key: str(merged["aiPrompts"].get(key, "")) for key in PROMPT_KEYS}

    def ai_settings(self, agent_type: str) -> dict[str, Any]:
        if agent_type not in ("remote", "local"):
            raise SettingsError(f"Unknown agent type: {agent_type!r}")
        merged = self.merged()
        prefix = "remote" if agent_type == "remote" else "local"
        defaults = self.defaults()
        analysis_settings = (
            defaults.get("analysis_settings", {})
            if isinstance(defaults.get("analysis_settings"), dict)
            else {}
        )
        return {
            "api_url": merged.get(f"{prefix}ApiUrl", ""),
            "api_key": merged.get(f"{prefix}ApiKey", ""),
            "model": merged.get(f"{prefix}Model", ""),
            "temperature": float(analysis_settings.get("temperature", 0.7)),
            "max_tokens": int(analysis_settings.get("max_tokens", 2000)),
        }

    # -- writing -------------------------------------------------------

    def save(self, data: Any) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise SettingsError("Settings payload must be a JSON object")

        with self._lock:
            current = self.user()
            cleaned: dict[str, Any] = {}
            for key in SETTING_KEYS - {"aiPrompts"}:
                value = data.get(key)
                if value is None:
                    continue
                if key in ("theme", "agent"):
                    if key == "theme" and value not in ("dark", "light"):
                        raise SettingsError("theme must be 'dark' or 'light'")
                    if key == "agent" and value not in ("remote", "local"):
                        raise SettingsError("agent must be 'remote' or 'local'")
                    cleaned[key] = value
                    continue
                if not isinstance(value, str):
                    raise SettingsError(f"{key} must be a string")
                if len(value) > MAX_SETTING_CHARS:
                    raise SettingsError(f"{key} is too long")
                if key.endswith("ApiUrl") and not _valid_url(value):
                    raise SettingsError(f"{key} must start with http:// or https://")
                # An empty API key in the form means "keep the stored one".
                if key.endswith("ApiKey") and not value:
                    if current.get(key):
                        cleaned[key] = current[key]
                    continue
                cleaned[key] = value

            if "aiPrompts" in data and isinstance(data["aiPrompts"], dict):
                prompts = {}
                for key, value in data["aiPrompts"].items():
                    if key not in PROMPT_KEYS:
                        continue
                    if not isinstance(value, str) or len(value) > MAX_SETTING_CHARS:
                        raise SettingsError(f"Invalid prompt: {key}")
                    prompts[key] = value
                cleaned["aiPrompts"] = prompts

            merged_user = dict(current)
            merged_user.update(cleaned)
            self._write(merged_user)
            return self.public_settings()

    def save_prompts(self, data: Any) -> dict[str, str]:
        if not isinstance(data, dict):
            raise SettingsError("Prompts payload must be a JSON object")
        prompts = {}
        for key, value in data.items():
            if key not in PROMPT_KEYS:
                continue
            if not isinstance(value, str) or len(value) > MAX_SETTING_CHARS:
                raise SettingsError(f"Invalid prompt: {key}")
            prompts[key] = value
        with self._lock:
            current = self.user()
            existing = current.get("aiPrompts") if isinstance(current.get("aiPrompts"), dict) else {}
            current["aiPrompts"] = {**existing, **prompts}
            self._write(current)
        return self.get_prompts()

    def _write(self, data: dict[str, Any]) -> None:
        tmp = self.config_path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=4, ensure_ascii=False)
        os.replace(tmp, self.config_path)
