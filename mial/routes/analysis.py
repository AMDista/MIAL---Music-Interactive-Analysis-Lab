"""Analysis, report and optional AI endpoints."""

from __future__ import annotations

import datetime
import io
import json
import logging
import re
import unicodedata
from typing import Any

from flask import Blueprint, current_app, jsonify, request, send_file

from ..ai import AIError, chat_completion
from ..analysis import (
    ADVANCED_ANALYSES,
    analyze_score,
    analyze_symmetry,
)
from ..storage import UploadError
from . import error_response, json_body, media_id_from, score_for

logger = logging.getLogger(__name__)
bp = Blueprint("analysis", __name__)

INTERVAL_EXPLANATION = (
    "P = Perfect\nM = Major\nm = Minor\n\n"
    "Examples:\n- P1 → Unison (same note repeated)\n- m2 → Minor second ascending\n"
    "- m-2 → Minor second descending\n- M2 → Major second ascending\n"
    "- M-2 → Major second descending\n- m3 → Minor third ascending\n"
    "- m-3 → Minor third descending\n- P4 → Perfect fourth ascending\n"
    "- P-4 → Perfect fourth descending\n- P5 → Perfect fifth ascending\n"
    "- P-5 → Perfect fifth descending\n- m6 → Minor sixth ascending\n"
    "- M6 → Major sixth ascending\n- m-7 → Minor seventh descending\n"
    "- P8 → Perfect octave ascending\n- P-8 → Perfect octave descending\n"
)


def _slugify(value: str) -> str:
    normalised = unicodedata.normalize("NFKD", value)
    ascii_only = "".join(ch for ch in normalised if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", ascii_only).strip("_")
    return cleaned or "Score"


def build_text_report(data: dict[str, Any]) -> str:
    lines: list[str] = ["=== SCORE REPORT ===\n\n"]
    lines.append(f"Title: {data.get('title', 'Untitled')}\n\n")

    general = data.get("general_info", {}) if isinstance(data.get("general_info"), dict) else {}
    lines.append(">>> GENERAL INFORMATION <<<\n")
    lines.append(f"Total number of instruments: {general.get('total_instruments', 0)}\n")
    lines.append("Instruments:\n")
    for name in general.get("instrument_names", []):
        lines.append(f"- {name}\n")
    lines.append(f"\nOverall key: {general.get('overall_key', 'Unknown')}\n")
    lines.append(f"Number of measures: {general.get('total_measures', 0)}\n")
    lines.append("Time signature(s):\n")
    for signature in general.get("time_signatures", []):
        lines.append(f"- {signature}\n")
    lines.append("\nNotes per instrument:\n")
    for instrument, quantity in (general.get("notes_per_instrument") or {}).items():
        lines.append(f"- {instrument}: {quantity} notes\n")

    lines.append("\n\n>>> MELODIC ANALYSIS <<<\n")
    melodic = data.get("melodic_analysis", {}) if isinstance(data.get("melodic_analysis"), dict) else {}
    for instrument, analysis_data in melodic.items():
        if not isinstance(analysis_data, dict):
            continue
        lines.append(f"\nInstrument: {instrument}\n")
        intervals = analysis_data.get("intervals") or {}
        if intervals:
            lines.append("Most common intervals:\n")
            for name, count in intervals.items():
                lines.append(f"- {name}: {count} times\n")
        if "ascending" in analysis_data:
            lines.append("Melodic direction:\n")
            lines.append(f"- Ascending: {analysis_data['ascending']}\n")
            lines.append(f"- Descending: {analysis_data.get('descending', 0)}\n")
            lines.append(f"- Mean direction: {float(analysis_data.get('mean_direction', 0)):.2f}\n")
        rhythm = analysis_data.get("rhythm")
        if isinstance(rhythm, dict):
            lines.append("Rhythm:\n")
            for value_name, count in (rhythm.get("values") or {}).items():
                lines.append(f"- {value_name}: {count} times\n")
            lines.append(f"- Average density: {float(rhythm.get('density', 0)):.2f} notes per measure\n")

    harmonic = data.get("harmonic_analysis", {}) if isinstance(data.get("harmonic_analysis"), dict) else {}
    if harmonic.get("selected_instruments"):
        lines.append("\n\n>>> HARMONIC REDUCTION ANALYSIS <<<\n")
        lines.append("Selected instruments:\n")
        for name in harmonic["selected_instruments"]:
            lines.append(f"- {name}\n")
        lines.append(f"\nReduction key: {harmonic.get('reduction_key', 'N/A')}\n")
        chord_report = harmonic.get("chord_report", [])
        lines.append(f"Number of measures in reduction: {len(chord_report)}\n")
        lines.append("\nChords per measure:\n")
        for measure_data in chord_report:
            lines.append(f"\nMeasure {measure_data.get('measure', '?')}: ")
            lines.append(", ".join(measure_data.get("chords", [])))
        lines.append("\n\nTonal functions per measure:\n")
        for measure_data in chord_report:
            lines.append(f"\nMeasure {measure_data.get('measure', '?')}: ")
            lines.append(", ".join(measure_data.get("tonal_functions", [])))

    lines.append("\n\n>>> INTERVAL EXPLANATION <<<\n")
    lines.append(
        "\nMelodic intervals are represented by codes composed of a letter and a number:\n\n"
        + INTERVAL_EXPLANATION
    )
    lines.append(
        "Melodic direction indicates the number of ascending and descending movements recorded, "
        "as well as the general trend (mean direction):\n"
        "- Positive value → ascending trend\n- Negative value → descending trend\n"
        "- Value close to zero → no predominant trend\n"
    )
    return "".join(lines)


@bp.route("/analyze", methods=["POST"])
def analyze() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        score = score_for(media_id)
        meta = current_app.extensions["mial_media"].get_meta(media_id) or {}
        result = analyze_score(
            score,
            harmonic_parts=data.get("harmonic_parts", []),
            analyze_intervals=bool(data.get("analyze_intervals", False)),
            analyze_direction=bool(data.get("analyze_direction", False)),
            analyze_rhythm=bool(data.get("analyze_rhythm", False)),
            title=meta.get("title"),
        )
        return jsonify(result)
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("analyze failed")
        return error_response(str(exc), 500)


@bp.route("/download_report", methods=["POST"])
def download_report() -> Any:
    try:
        data = json_body()
        content = build_text_report(data).encode("utf-8")
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M")
        filename = f"Report_{_slugify(str(data.get('title', 'Score')))[:60]}_{timestamp}.txt"
        return send_file(
            io.BytesIO(content),
            mimetype="text/plain; charset=utf-8",
            as_attachment=True,
            download_name=filename,
        )
    except Exception as exc:
        logger.exception("download_report failed")
        return error_response(str(exc), 500)


@bp.route("/api/detect-tonality", methods=["POST"])
def detect_tonality() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        score = score_for(media_id)
        try:
            key_sig = score.analyze("key")
        except Exception:
            key_sig = None
        if key_sig is not None:
            return jsonify({
                "tonality_detected": True,
                "tonality": str(key_sig.tonic),
                "mode": key_sig.mode,
                "tonic_pitch_class": int(key_sig.tonic.pitchClass),
            })
        return jsonify({
            "tonality_detected": False,
            "message": "Nenhuma tonalidade clara detectada",
        })
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("detect-tonality failed")
        return error_response(str(exc), 400)


@bp.route("/api/advanced-analysis", methods=["POST"])
def advanced_analysis() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        analysis_type = str(data.get("analysis_type", ""))
        try:
            part_index = int(data.get("part_index", 0))
        except (TypeError, ValueError):
            return error_response("part_index must be an integer", 400)
        environment = data.get("environment", "tonal")
        if environment not in ("tonal", "serial"):
            return error_response("environment must be 'tonal' or 'serial'", 400)

        score = score_for(media_id)
        if analysis_type == "symmetry":
            motif_length = data.get("motif_length")
            if motif_length is not None:
                try:
                    motif_length = int(motif_length)
                except (TypeError, ValueError):
                    return error_response("motif_length must be an integer", 400)
                if not 4 <= motif_length <= 32:
                    return error_response("motif_length must be between 4 and 32", 400)
            result = analyze_symmetry(score, part_index, environment=environment, motif_length=motif_length)
        elif analysis_type == "symmetry_music21":
            result = analyze_symmetry(score, part_index, environment="serial")
        elif analysis_type in ADVANCED_ANALYSES:
            result = ADVANCED_ANALYSES[analysis_type](score)
        else:
            return error_response("Unknown analysis type", 400)
        return jsonify(result)
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("advanced-analysis failed")
        return error_response(str(exc), 500)


@bp.route("/api/analyze_with_ai", methods=["POST"])
def analyze_with_ai() -> Any:
    config = current_app.extensions["mial_config"]
    try:
        data = json_body()
        piano_roll_data = data.get("piano_roll_data")
        prompt = str(data.get("prompt") or "")
        agent_type = str(data.get("agent_type") or "remote")
        instrument_names = "Unknown"
        if isinstance(piano_roll_data, list) and piano_roll_data:
            instrument_names = ", ".join(
                str(inst.get("name", "Unknown")) for inst in piano_roll_data if isinstance(inst, dict)
            )
        full_prompt = (
            f"Instruments: {instrument_names}\n\n"
            f"Piano Roll Data (JSON):\n{json.dumps(piano_roll_data, indent=2)}\n\n"
            f"Analysis Prompt:\n{prompt}\n\n"
            "Please provide a detailed and structured analysis in Markdown."
        )
        content = chat_completion(
            config,
            agent_type,
            [
                {
                    "role": "system",
                    "content": "You are a music analysis expert. Provide detailed and well-structured analyses in Markdown format.",
                },
                {"role": "user", "content": full_prompt},
            ],
        )
        return jsonify({"analysis_result": content})
    except AIError as exc:
        return error_response(str(exc), 400)
    except Exception as exc:
        logger.exception("analyze_with_ai failed")
        return error_response(f"Error in AI analysis: {exc}", 500)


@bp.route("/api/chat", methods=["POST"])
def chat_with_ai() -> Any:
    config = current_app.extensions["mial_config"]
    try:
        data = json_body()
        message = str(data.get("message") or "").strip()
        if not message:
            return error_response("Empty message", 400)
        agent_type = str(data.get("agent_type") or "remote")
        system_prompt = (
            "You are a musical assistant specialized in music theory and analysis.\n"
            "Your goal is to help the user understand the musical analysis that has just been done "
            "or answer general questions about music.\n"
            "Be concise, helpful, and polite. Always answer in English."
        )
        response_text = chat_completion(
            config,
            agent_type,
            [{"role": "system", "content": system_prompt}, {"role": "user", "content": message}],
        )
        return jsonify({"response": response_text})
    except AIError as exc:
        return error_response(str(exc), 400)
    except Exception as exc:
        logger.exception("chat failed")
        return error_response(str(exc), 500)


@bp.route("/api/ai/chat", methods=["POST"])
def ai_proxy() -> Any:
    """Pass-through for the browser UI so API keys stay on the server."""
    config = current_app.extensions["mial_config"]
    try:
        data = json_body()
        agent_type = str(data.get("agent_type") or "remote")
        temperature = data.get("temperature")
        max_tokens = data.get("max_tokens")
        content = chat_completion(
            config,
            agent_type,
            data.get("messages"),
            temperature=float(temperature) if temperature is not None else None,
            max_tokens=int(max_tokens) if max_tokens is not None else None,
        )
        return jsonify({"content": content})
    except (AIError, TypeError, ValueError) as exc:
        return error_response(str(exc), 400)
    except Exception as exc:
        logger.exception("ai proxy failed")
        return error_response(str(exc), 500)
