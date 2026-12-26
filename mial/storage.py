"""Upload storage: server-generated IDs, bounded size, TTL cleanup."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

ALLOWED_EXTENSIONS = {".xml", ".musicxml", ".mxl"}
ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")


class UploadError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class MediaStore:
    def __init__(self, root: Path, *, ttl_seconds: int = 24 * 3600, max_bytes: int = 50 * 1024 * 1024):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.ttl_seconds = ttl_seconds
        self.max_bytes = max_bytes

    # -- validation ----------------------------------------------------

    @staticmethod
    def is_valid_id(media_id: Any) -> bool:
        return isinstance(media_id, str) and bool(ID_PATTERN.match(media_id))

    def _media_dir(self, media_id: str) -> Path:
        if not self.is_valid_id(media_id):
            raise UploadError("Ficheiro não encontrado", 404)
        directory = (self.root / media_id).resolve()
        if not directory.is_relative_to(self.root.resolve()):
            raise UploadError("Ficheiro não encontrado", 404)
        return directory

    # -- public API ----------------------------------------------------

    def save_upload(self, file_storage: Any) -> dict[str, Any]:
        original_name = Path(str(getattr(file_storage, "filename", "") or "")).name.strip()
        if not original_name:
            raise UploadError("Nenhum ficheiro escolhido")
        extension = Path(original_name).suffix.lower()
        if extension not in ALLOWED_EXTENSIONS:
            raise UploadError(
                "Formato não suportado. Use MusicXML (.xml, .musicxml) ou .mxl"
            )

        media_id = uuid.uuid4().hex
        directory = self.root / media_id
        directory.mkdir(parents=True, exist_ok=False)
        destination = directory / f"source{extension}"
        hasher = hashlib.sha256()
        size = 0
        try:
            with open(destination, "wb") as out:
                while True:
                    chunk = file_storage.stream.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise UploadError(
                            f"Ficheiro demasiado grande (limite: {self.max_bytes // (1024 * 1024)} MB)",
                            413,
                        )
                    hasher.update(chunk)
                    out.write(chunk)
        except UploadError:
            shutil.rmtree(directory, ignore_errors=True)
            raise
        except Exception:
            shutil.rmtree(directory, ignore_errors=True)
            raise

        if size == 0:
            shutil.rmtree(directory, ignore_errors=True)
            raise UploadError("Ficheiro vazio")

        meta = {
            "media_id": media_id,
            "original_name": original_name,
            "stored_name": destination.name,
            "size": size,
            "sha256": hasher.hexdigest(),
            "created_at": time.time(),
        }
        self._write_meta(media_id, meta)
        return meta

    def get_meta(self, media_id: Any) -> dict[str, Any] | None:
        try:
            directory = self._media_dir(str(media_id))
        except UploadError:
            return None
        meta_path = directory / "meta.json"
        if not meta_path.exists():
            return None
        try:
            with open(meta_path, encoding="utf-8") as handle:
                meta = json.load(handle)
        except (OSError, json.JSONDecodeError):
            return None
        meta.setdefault("media_id", media_id)
        return meta if isinstance(meta, dict) else None

    def update_meta(self, media_id: str, **fields: Any) -> None:
        meta = self.get_meta(media_id)
        if meta is None:
            return
        meta.update(fields)
        self._write_meta(media_id, meta)

    def get_path(self, media_id: Any) -> Path:
        directory = self._media_dir(str(media_id))
        meta = self.get_meta(media_id)
        if meta is None:
            raise UploadError("Ficheiro não encontrado", 404)
        stored = directory / str(meta.get("stored_name", ""))
        if not stored.is_file() or not stored.resolve().is_relative_to(self.root.resolve()):
            raise UploadError("Ficheiro não encontrado", 404)
        return stored

    def delete(self, media_id: Any) -> bool:
        try:
            directory = self._media_dir(str(media_id))
        except UploadError:
            return False
        if not directory.exists():
            return False
        shutil.rmtree(directory, ignore_errors=True)
        return True

    def cleanup_expired(self) -> int:
        cutoff = time.time() - self.ttl_seconds
        removed = 0
        if not self.root.exists():
            return 0
        for entry in self.root.iterdir():
            if not entry.is_dir() or not self.is_valid_id(entry.name):
                continue
            candidates = [entry / "meta.json", *[entry / f"source{ext}" for ext in ALLOWED_EXTENSIONS]]
            mtimes = [candidate.stat().st_mtime for candidate in candidates if candidate.exists()]
            mtime = max(mtimes) if mtimes else 0
            if mtime and mtime < cutoff:
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
        return removed

    def touch(self, media_id: str) -> None:
        try:
            directory = self._media_dir(media_id)
            meta_path = directory / "meta.json"
            if meta_path.exists():
                meta_path.touch()
        except (UploadError, OSError):
            pass

    def list_ids(self) -> set[str]:
        if not self.root.exists():
            return set()
        return {
            entry.name
            for entry in self.root.iterdir()
            if entry.is_dir() and self.is_valid_id(entry.name)
        }

    def _write_meta(self, media_id: str, meta: dict[str, Any]) -> None:
        directory = self.root / media_id
        meta_path = directory / "meta.json"
        tmp = directory / "meta.json.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(meta, handle, indent=2, ensure_ascii=False)
        tmp.replace(meta_path)


def musicxml_title(path: Path) -> str | None:
    """Read the title from a MusicXML file (credit, work-title or movement-title)."""
    path = Path(path)
    try:
        if path.suffix.lower() == ".mxl":
            with zipfile.ZipFile(path) as archive:
                names = [
                    name for name in archive.namelist()
                    if name.endswith(".xml") and not name.startswith("META-INF/")
                ]
                if not names:
                    return None
                root = ET.fromstring(archive.read(names[0]))
        else:
            root = ET.parse(path).getroot()
    except Exception:
        return None

    for credit in root.findall("credit"):
        credit_type = credit.find("credit-type")
        if credit_type is not None and (credit_type.text or "").strip().lower() == "title":
            words = credit.find("credit-words")
            if words is not None and words.text and words.text.strip():
                return words.text.strip()
    for tag in ("work-title", "movement-title"):
        element = root.find(f".//{tag}")
        if element is not None and element.text and element.text.strip():
            return element.text.strip()
    return None
