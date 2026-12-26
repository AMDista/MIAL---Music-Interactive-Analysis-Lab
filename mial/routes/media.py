"""Score upload and MusicXML/visualisation data endpoints."""

from __future__ import annotations

import copy
import logging
from pathlib import Path
from typing import Any

from flask import Blueprint, current_app, jsonify, request
from music21 import chord as chord_module
from music21 import meter, note, stream

from ..score import (
    copy_measure_header,
    extract_measures,
    measure_list,
    part_name,
    score_summary,
    score_to_musicxml,
    unique_part_names,
)
from ..storage import UploadError, musicxml_title
from . import error_response, json_body, media_id_from, score_for

logger = logging.getLogger(__name__)
bp = Blueprint("media", __name__)

MAX_MEASURES = 50
MAX_INSTRUMENTS = 8


def _notes_payload(score: Any, part_indices: list[int], *, expand_repeats: bool) -> list[dict[str, Any]]:
    working = copy.deepcopy(score) if expand_repeats else score
    if expand_repeats:
        try:
            working = working.expandRepeats()
        except Exception as exc:  # pragma: no cover - depends on score features
            logger.warning("Could not expand repeats: %s", exc)

    instruments: list[dict[str, Any]] = []
    names = unique_part_names(working)
    for index in part_indices:
        if index < 0 or index >= len(working.parts):
            continue
        part = working.parts[index]
        flat_part = part.flatten()
        notes_data: list[dict[str, Any]] = []
        for element in flat_part.notes:
            offset = float(element.offset)
            duration = float(element.quarterLength)
            velocity = getattr(element.volume, "velocity", None) or 64 if hasattr(element, "volume") else 64
            if isinstance(element, note.Note):
                notes_data.append(_note_payload(element.pitch, offset, duration, velocity))
            elif isinstance(element, chord_module.Chord) or element.isChord:
                for chord_note in element.notes:
                    notes_data.append(_note_payload(chord_note.pitch, offset, duration, velocity))
        instruments.append({"index": index, "name": names[index], "notes": notes_data})
    return instruments


def _note_payload(pitch_obj: Any, offset: float, duration: float, velocity: Any) -> dict[str, Any]:
    return {
        "pitch": int(pitch_obj.midi),
        "name": pitch_obj.nameWithOctave,
        "start": offset,
        "duration": duration,
        "velocity": velocity,
    }


@bp.route("/upload", methods=["POST"])
def upload() -> Any:
    file = request.files.get("file")
    if file is None:
        return error_response("No file sent", 400)
    store = current_app.extensions["mial_media"]
    scores = current_app.extensions["mial_scores"]
    store.cleanup_expired()
    try:
        meta = store.save_upload(file)
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)

    media_id = meta["media_id"]
    try:
        score = scores.get(media_id)
    except (UploadError, ValueError) as exc:
        store.delete(media_id)
        message = exc.message if isinstance(exc, UploadError) else str(exc)
        return error_response(message, 400)

    try:
        title_hint = musicxml_title(store.get_path(media_id)) or Path(meta["original_name"]).stem
        summary = score_summary(score, title_hint)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("Score summary failed for %s", media_id)
        store.delete(media_id)
        return error_response(f"Erro ao analisar a partitura: {exc}", 400)

    store.update_meta(media_id, title=summary["title"])
    return jsonify({"media_id": media_id, "filename": meta["original_name"], **summary})


@bp.route("/api/get-parts", methods=["POST"])
def get_parts() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        score = score_for(media_id)
        parts_info = []
        for index, part in enumerate(score.parts):
            instrument = part.getInstrument()
            instrument_name = instrument.instrumentName if instrument is not None else None
            parts_info.append({
                "index": index,
                "name": part_name(score, index),
                "instrument": instrument_name or "Unknown",
                "notes_count": len([n for n in part.recurse().notes if isinstance(n, note.Note)]),
            })
        return jsonify({"parts": parts_info})
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("get-parts failed")
        return error_response(str(exc), 500)


@bp.route("/api/piano_roll", methods=["POST"])
def get_piano_roll_data() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        score = score_for(media_id)
        instruments = _notes_payload(score, list(range(len(score.parts))), expand_repeats=True)
        return jsonify({"instruments": instruments, "media_id": media_id})
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("piano_roll failed")
        return error_response(str(exc), 500)


@bp.route("/comparison_data", methods=["POST"])
def get_comparison_data() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        score = score_for(media_id)
        raw_indices = data.get("instrument_indices", [])
        if not isinstance(raw_indices, list):
            return error_response("instrument_indices must be a list", 400)
        indices: list[int] = []
        for raw in raw_indices:
            try:
                value = int(raw)
            except (TypeError, ValueError):
                continue
            if 0 <= value < len(score.parts) and value not in indices:
                indices.append(value)
        if len(indices) > MAX_INSTRUMENTS:
            return error_response(f"Select at most {MAX_INSTRUMENTS} instruments", 400)
        if not indices:
            return error_response("No valid instruments selected", 400)

        instruments = _notes_payload(score, indices, expand_repeats=True)
        working = copy.deepcopy(score)
        try:
            working = working.expandRepeats()
        except Exception:
            pass
        time_sigs = working.flatten().getElementsByClass(meter.TimeSignature)
        measure_duration_beats = int(time_sigs[0].numerator) if time_sigs else 4
        return jsonify({
            "instruments": instruments,
            "measure_duration_beats": measure_duration_beats,
            "media_id": media_id,
        })
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("comparison_data failed")
        return error_response(f"Error processing comparison data: {exc}", 500)


@bp.route("/api/analysis/render-staff", methods=["POST"])
def render_staff() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        measures = data.get("measures", [])
        if not isinstance(measures, list) or not measures:
            return error_response("No measures provided", 400)
        try:
            measures = [int(value) for value in measures]
        except (TypeError, ValueError):
            return error_response("measures must be a list of integers", 400)
        if len(measures) > MAX_MEASURES:
            return error_response(f"Too many measures (max {MAX_MEASURES})", 400)
        try:
            part_index = int(data.get("part_index", 0))
        except (TypeError, ValueError):
            return error_response("part_index must be an integer", 400)

        score = score_for(media_id)
        try:
            musicxml, metadata = extract_measures(score, measures, part_index)
        except ValueError as exc:
            return error_response(str(exc), 400)
        return jsonify({"musicxml": musicxml, "metadata": metadata})
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("render-staff failed")
        return error_response(f"Failed to extract measures: {exc}", 500)


def _measure_range(score: Any, part: Any, start_measure: int, end_measure: int | None) -> list[Any]:
    measures = measure_list(part)
    total = len(measures)
    if start_measure < 1:
        start_measure = 1
    if end_measure is None or end_measure > total:
        end_measure = total
    if end_measure < start_measure:
        return []
    return measures[start_measure - 1 : end_measure]


def _filtered_part(source_part: Any, start_measure: int, end_measure: int | None) -> Any:
    selected = _measure_range(None, source_part, start_measure, end_measure)
    new_part = stream.Part()
    new_part.id = source_part.id
    new_part.partName = source_part.partName
    copy_measure_header(new_part, source_part)
    for measure in selected:
        new_part.append(copy.deepcopy(measure))
    return new_part


@bp.route("/get_instrument_musicxml", methods=["POST"])
def get_instrument_musicxml() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        score = score_for(media_id)
        try:
            instrument_index = int(data.get("instrument_index", 0))
            start_measure = int(data.get("start_measure", 1))
            raw_end = data.get("end_measure")
            end_measure = int(raw_end) if raw_end not in (None, "") else None
        except (TypeError, ValueError):
            return error_response("Invalid measure or instrument index", 400)
        if instrument_index < 0 or instrument_index >= len(score.parts):
            return error_response(f"Instrument index {instrument_index} out of range", 400)

        part = score.parts[instrument_index]
        if end_measure is not None:
            part = _filtered_part(part, start_measure, end_measure)
        new_score = stream.Score()
        if score.metadata is not None:
            new_score.metadata = copy.deepcopy(score.metadata)
        new_score.append(part)
        musicxml = score_to_musicxml(new_score)
        return jsonify({
            "musicxml": musicxml,
            "instrument_name": part_name(score, instrument_index),
            "measures": f"{start_measure}-{end_measure or 'end'}",
        })
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("get_instrument_musicxml failed")
        return error_response(str(exc), 500)


@bp.route("/get_combined_musicxml", methods=["POST"])
def get_combined_musicxml() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        score = score_for(media_id)
        raw_indices = data.get("instrument_indices", [])
        if not isinstance(raw_indices, list) or not raw_indices:
            return error_response("No instruments selected", 400)
        indices: list[int] = []
        for raw in raw_indices:
            try:
                value = int(raw)
            except (TypeError, ValueError):
                continue
            if value < 0 or value >= len(score.parts):
                return error_response(f"Instrument index {value} out of range", 400)
            if value not in indices:
                indices.append(value)
        if len(indices) > MAX_INSTRUMENTS:
            return error_response(f"Select at most {MAX_INSTRUMENTS} instruments", 400)
        try:
            start_measure = int(data.get("start_measure", 1))
            raw_end = data.get("end_measure")
            end_measure = int(raw_end) if raw_end not in (None, "") else None
        except (TypeError, ValueError):
            return error_response("Invalid measure range", 400)

        combined = stream.Score()
        if score.metadata is not None:
            combined.metadata = copy.deepcopy(score.metadata)
        names = unique_part_names(score)
        instrument_names: list[str] = []
        for index in indices:
            part = score.parts[index]
            instrument_names.append(names[index])
            if end_measure is not None:
                combined.append(_filtered_part(part, start_measure, end_measure))
            else:
                combined.append(copy.deepcopy(part))
        musicxml = score_to_musicxml(combined)
        return jsonify({
            "musicxml": musicxml,
            "instrument_names": instrument_names,
            "instrument_count": len(indices),
            "measures": f"{start_measure}-{end_measure or 'end'}",
        })
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("get_combined_musicxml failed")
        return error_response(str(exc), 500)
