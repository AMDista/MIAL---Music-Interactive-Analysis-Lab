"""Score parsing (with cache) and MusicXML extraction helpers."""

from __future__ import annotations

import copy
import logging
import re
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from music21 import clef, converter, key, meter, stream

from .storage import MediaStore, UploadError

logger = logging.getLogger(__name__)

MEASURE_LIKE = ("Measure",)


class ScoreCache:
    """Small TTL/LRU cache of parsed scores keyed by media_id."""

    def __init__(self, media_store: MediaStore, *, ttl_seconds: int = 3600, max_entries: int = 16):
        self.media_store = media_store
        self.ttl_seconds = ttl_seconds
        self.max_entries = max(1, max_entries)
        self._cache: "OrderedDict[str, tuple[Any, float]]" = OrderedDict()
        self._lock = threading.Lock()

    def get(self, media_id: str) -> Any:
        path = self.media_store.get_path(media_id)
        with self._lock:
            entry = self._cache.get(media_id)
            if entry is not None:
                score, timestamp = entry
                if time.time() - timestamp < self.ttl_seconds:
                    self._cache.move_to_end(media_id)
                    return score
                self._cache.pop(media_id, None)
                logger.info("Score cache expired for %s", media_id)

        try:
            score = converter.parse(str(path))
        except Exception as exc:  # music21 raises many different exception types
            raise ValueError(f"Não foi possível ler a partitura: {exc}") from exc

        with self._lock:
            self._cache[media_id] = (score, time.time())
            self._cache.move_to_end(media_id)
            self._purge_expired_locked()
            while len(self._cache) > self.max_entries:
                evicted, _ = self._cache.popitem(last=False)
                logger.info("Score cache evicted %s", evicted)
        self.media_store.touch(media_id)
        return score

    def invalidate(self, media_id: str) -> None:
        with self._lock:
            self._cache.pop(media_id, None)

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()

    def _purge_expired_locked(self) -> None:
        cutoff = time.time() - self.ttl_seconds
        for key_id in [k for k, (_, ts) in self._cache.items() if ts < cutoff]:
            self._cache.pop(key_id, None)


# -- score helpers -----------------------------------------------------


def part_name(score: Any, index: int) -> str:
    name = score.parts[index].partName
    return name if name else f"Part {index + 1}"


def unique_part_names(score: Any) -> dict[int, str]:
    """Part names disambiguated so they can be used as dictionary keys."""
    names: dict[int, str] = {}
    seen: dict[str, int] = {}
    for index in range(len(score.parts)):
        base = part_name(score, index)
        count = seen.get(base, 0) + 1
        seen[base] = count
        names[index] = base if count == 1 else f"{base} ({count})"
    return names


def measure_number(measure: Any, index: int) -> int:
    number = getattr(measure, "number", None)
    if isinstance(number, int):
        return number
    try:
        return int(str(number))
    except (TypeError, ValueError):
        return index + 1


def measure_list(part: Any) -> list[Any]:
    return list(part.getElementsByClass(MEASURE_LIKE))


def score_title(score: Any, fallback: str = "Untitled") -> str:
    try:
        title = score.metadata.title if score.metadata else None
    except Exception:
        title = None
    if title:
        return str(title)
    return fallback


def score_summary(score: Any, fallback_title: str = "Untitled") -> dict[str, Any]:
    """General information about a score, as returned by /upload."""
    total_instruments = len(score.parts)
    instrument_names = [part_name(score, i) for i in range(len(score.parts))]

    try:
        overall_key = score.analyze("key")
        key_label = f"{overall_key.tonic.name} {overall_key.mode}"
    except Exception:
        overall_key = None
        key_label = "Unknown"

    total_measures = len(measure_list(score.parts[0])) if score.parts else 0

    time_signatures: list[str] = []
    first_ts = None
    measure_duration_beats = 4
    for ts in score.recurse().getElementsByClass(meter.TimeSignature):
        ratio = ts.ratioString
        if ratio not in time_signatures:
            time_signatures.append(ratio)
        if first_ts is None:
            first_ts = ts
            measure_duration_beats = ts.numerator

    first_time_signature = (
        f"{measure_duration_beats}/{first_ts.denominator if first_ts else 4}"
    )

    return {
        "title": score_title(score, fallback_title),
        "total_instruments": total_instruments,
        "instrument_names": instrument_names,
        "overall_key": key_label,
        "total_measures": total_measures,
        "time_signatures": time_signatures,
        "first_time_signature": first_time_signature,
        "measure_duration_beats": measure_duration_beats,
    }


def score_to_musicxml(score: Any) -> str:
    with tempfile.NamedTemporaryFile(mode="w", suffix=".musicxml", delete=False, encoding="utf-8") as tmp:
        tmp_path = tmp.name
    try:
        score.write("musicxml", fp=tmp_path)
        with open(tmp_path, encoding="utf-8") as handle:
            return handle.read()
    finally:
        try:
            Path(tmp_path).unlink(missing_ok=True)
        except OSError:
            pass


def copy_measure_header(target_part: Any, source_part: Any) -> None:
    """Copy initial clef/key/time/instrument elements into a new part."""
    copied = False
    for element in source_part.flatten():
        if isinstance(element, (clef.Clef, key.KeySignature, meter.TimeSignature)):
            target_part.insert(0, copy.deepcopy(element))
            copied = True
    if not copied:
        for element in source_part.getElementsByClass(["Instrument", "Clef", "KeySignature", "TimeSignature"]):
            target_part.insert(0, copy.deepcopy(element))


def extract_measures(score: Any, measure_numbers: list[int], part_index: int = 0) -> tuple[str, dict[str, Any]]:
    """Build a trimmed MusicXML score with the requested measures of one part."""
    if not measure_numbers:
        raise ValueError("measure_numbers must be a non-empty list")
    if part_index < 0 or part_index >= len(score.parts):
        raise ValueError(
            f"Part index {part_index} out of range (total parts: {len(score.parts)})"
        )

    source_part = score.parts[part_index]
    all_measures = measure_list(source_part)
    invalid = sorted({m for m in measure_numbers if m < 1 or m > len(all_measures)})
    if invalid:
        raise ValueError(f"Invalid measure numbers {invalid}. Valid range: 1-{len(all_measures)}")

    new_score = stream.Score()
    # Fragments are engraved standalone (one measure at a time in the harmony
    # review): do not carry the movement title, which would be cropped there.
    new_part = stream.Part()
    new_part.partName = source_part.partName
    copy_measure_header(new_part, source_part)

    for number in sorted(set(measure_numbers)):
        new_part.append(copy.deepcopy(all_measures[number - 1]))
    new_score.append(new_part)

    musicxml = score_to_musicxml(new_score)
    # Standalone fragments carry no movement title (Verovio would crop it).
    musicxml = re.sub(r"<movement-title>.*?</movement-title>", "", musicxml, flags=re.DOTALL)
    musicxml = re.sub(r"<work>.*?</work>", "", musicxml, flags=re.DOTALL)
    return musicxml, {
        "measures": sorted(set(measure_numbers)),
        **calculate_gaps(measure_numbers),
        "part_name": part_name(score, part_index),
        "total_measures": len(set(measure_numbers)),
    }


def calculate_gaps(measure_numbers: list[int]) -> dict[str, Any]:
    if not measure_numbers:
        return {"is_contiguous": True, "gaps": [], "total_measures": 0}
    ordered = sorted(set(measure_numbers))
    gaps = []
    for current, nxt in zip(ordered, ordered[1:]):
        if nxt - current > 1:
            gaps.append({"from": current, "to": nxt, "gap": nxt - current - 1})
    return {
        "is_contiguous": len(gaps) == 0,
        "gaps": gaps,
        "total_measures": len(ordered),
    }


__all__ = [
    "ScoreCache",
    "UploadError",
    "calculate_gaps",
    "copy_measure_header",
    "extract_measures",
    "measure_list",
    "measure_number",
    "part_name",
    "score_summary",
    "score_title",
    "score_to_musicxml",
    "unique_part_names",
]
