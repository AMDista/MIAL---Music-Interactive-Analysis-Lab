"""Persistent analysis states per uploaded score (thesis four-state protocol)."""

from __future__ import annotations

import json
import re
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MEDIA_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
STATES = ("naive", "script", "llm", "humana")


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AnalysisStore:
    """Stores the four reading states of each score under instance/analyses/<media_id>/."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _directory(self, media_id: str) -> Path:
        if not isinstance(media_id, str) or not MEDIA_ID_PATTERN.match(media_id):
            raise ValueError("Invalid media_id")
        return self.root / media_id

    def _file(self, media_id: str) -> Path:
        return self._directory(media_id) / "harmony.json"

    def load(self, media_id: str) -> dict[str, Any]:
        path = self._file(media_id)
        if not path.exists():
            return {"media_id": media_id, "states": {}}
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict) and isinstance(data.get("states"), dict):
                data.setdefault("media_id", media_id)
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {"media_id": media_id, "states": {}}

    def _write(self, media_id: str, data: dict[str, Any]) -> None:
        directory = self._directory(media_id)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / "harmony.json"
        tmp = directory / "harmony.json.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=1, ensure_ascii=False)
        tmp.replace(target)

    def save_state(
        self,
        media_id: str,
        state: str,
        payload: Any,
        *,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if state not in STATES:
            raise ValueError(f"Unknown state: {state}")
        self._directory(media_id).mkdir(parents=True, exist_ok=True)
        with self._lock:
            data = self.load(media_id)
            data["media_id"] = media_id
            data["updated_at"] = _utcnow()
            data["states"][state] = {
                "saved_at": _utcnow(),
                "meta": meta or {},
                "data": payload,
            }
            self._write(media_id, data)
        return data

    def get_context(self, media_id: str) -> dict[str, Any]:
        context = self.load(media_id).get("context")
        return context if isinstance(context, dict) else {}

    def set_context(self, media_id: str, context: dict[str, Any]) -> dict[str, Any]:
        self._directory(media_id).mkdir(parents=True, exist_ok=True)
        with self._lock:
            data = self.load(media_id)
            data["media_id"] = media_id
            data["context"] = context if isinstance(context, dict) else {}
            data["updated_at"] = _utcnow()
            self._write(media_id, data)
        return data

    def get_state(self, media_id: str, state: str) -> dict[str, Any] | None:
        return self.load(media_id).get("states", {}).get(state)

    def clear(self, media_id: str) -> bool:
        try:
            directory = self._directory(media_id)
        except ValueError:
            return False
        if not directory.exists():
            return False
        shutil.rmtree(directory, ignore_errors=True)
        return True

    def cleanup_orphans(self, valid_media_ids: set[str]) -> int:
        """Remove analysis directories whose upload no longer exists."""
        removed = 0
        if not self.root.exists():
            return 0
        for entry in self.root.iterdir():
            if entry.is_dir() and entry.name not in valid_media_ids:
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
        return removed
