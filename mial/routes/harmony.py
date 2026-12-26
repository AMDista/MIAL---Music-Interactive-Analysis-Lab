"""Harmony reading endpoints (four-state method: naive / script / llm / human)."""

from __future__ import annotations

import csv
import io
import logging
from typing import Any

from flask import Blueprint, Response, current_app, jsonify

from ..analysis.harmony import HarmonyError, analyse_harmony, flat_script_chords, role_for
from ..analysis.preflight import run_preflight
from ..score import part_name
from ..storage import UploadError
from . import error_response, json_body, media_id_from, score_for

logger = logging.getLogger(__name__)
bp = Blueprint("harmony", __name__)


def _analyses():
    return current_app.extensions["mial_analyses"]


def _media():
    return current_app.extensions["mial_media"]


def _valid_part_indexes(values: Any, score: Any, label: str) -> list[int]:
    if not isinstance(values, list):
        raise HarmonyError(f"{label} deve ser uma lista de índices de parte")
    indexes: list[int] = []
    for raw in values:
        try:
            index = int(raw)
        except (TypeError, ValueError):
            raise HarmonyError(f"{label}: índice inválido") from None
        if index < 0 or index >= len(score.parts):
            raise HarmonyError(f"{label}: índice {index} fora do intervalo")
        if index not in indexes:
            indexes.append(index)
    return indexes


def _parse_roles(data: dict[str, Any], score: Any) -> dict[int, str] | None:
    melody_raw = data.get("melody_part")
    bass_raw = data.get("bass_parts")
    if melody_raw in (None, "") and bass_raw in (None, []):
        return None
    roles: dict[int, str] = {
        index: role_for(part_name(score, index)) for index in range(len(score.parts))
    }
    if bass_raw not in (None, ""):
        for index in _valid_part_indexes(bass_raw, score, "bass_parts"):
            roles[index] = "bass"
    if melody_raw not in (None, ""):
        try:
            melody_index = int(melody_raw)
        except (TypeError, ValueError):
            raise HarmonyError("melody_part: índice inválido") from None
        if melody_index < 0 or melody_index >= len(score.parts):
            raise HarmonyError(f"melody_part: índice {melody_index} fora do intervalo")
        for index, role in list(roles.items()):
            if role == "mel" and index != melody_index:
                roles[index] = "inner"
        roles[melody_index] = "mel"
    return roles


@bp.route("/api/harmony/preflight", methods=["POST"])
def harmony_preflight() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        score = score_for(media_id)
        meta = _media().get_meta(media_id) or {}
        result = run_preflight(score, _media().get_path(media_id), meta.get("original_name", "score.musicxml"))
        result["media_id"] = media_id
        return jsonify(result)
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("harmony preflight failed")
        return error_response(str(exc), 500)


@bp.route("/api/harmony/proposal", methods=["POST"])
def harmony_proposal() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        score = score_for(media_id)
        roles_override = _parse_roles(data, score)
        proposal = analyse_harmony(score, roles_override=roles_override)
        meta = _media().get_meta(media_id) or {}
        preflight_data = run_preflight(
            score, _media().get_path(media_id), meta.get("original_name", "score.musicxml")
        )

        naive_payload = {
            "method": "naive",
            "key": proposal["key"],
            "measures": [
                {
                    "idx": measure["idx"],
                    "number": measure["number"],
                    "ts": measure["ts"],
                    "naive": measure.get("naive", ""),
                }
                for measure in proposal["measures"]
            ],
        }
        analyses = _analyses()
        analyses.save_state(
            media_id, "naive", naive_payload, meta={"source": "chordify (music21 sem ajustes)"}
        )
        analyses.save_state(
            media_id,
            "script",
            proposal,
            meta={
                "source": "acordes_tempo (music21 sob script)",
                "roles_override": roles_override or {},
                "preflight": preflight_data,
            },
        )
        return jsonify({"preflight": preflight_data, "proposal": proposal})
    except HarmonyError as exc:
        return error_response(str(exc), 400)
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("harmony proposal failed")
        return error_response(str(exc), 500)


@bp.route("/api/harmony/state", methods=["POST"])
def harmony_state() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        stored = _analyses().load(media_id)
        return jsonify({"harmony": stored})
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("harmony state failed")
        return error_response(str(exc), 500)


def build_proposal_csv(proposal: dict[str, Any]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "compasso",
            "numero",
            "formula",
            "offset_seminimas",
            "cifra_proposta",
            "grau",
            "funcao",
            "pontuacao",
            "cifra_sem_ajustes",
        ]
    )
    naive_by_idx = {
        measure["idx"]: measure.get("naive", "") for measure in proposal.get("measures", [])
    }
    for row in flat_script_chords(proposal):
        writer.writerow(
            [
                row["measure_index"] + 1,
                row["measure_number"],
                row["ts"],
                f"{row['off']:g}",
                row.get("label", ""),
                row.get("roman", ""),
                row.get("function", ""),
                f"{row.get('score', 0):.2f}",
                naive_by_idx.get(row["measure_index"], ""),
            ]
        )
    return buffer.getvalue()


@bp.route("/api/harmony/export", methods=["POST"])
def harmony_export() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        fmt = str(data.get("format") or "json").lower()
        if fmt not in ("json", "csv"):
            return error_response("Formato inválido. Use json ou csv.", 400)
        states = _analyses().load(media_id).get("states", {})
        script_state = states.get("script")
        if not script_state:
            return error_response("Ainda não há proposta guardada para este ficheiro", 404)
        proposal = script_state["data"]
        if fmt == "csv":
            content = build_proposal_csv(proposal)
            media_type = "text/csv"
        else:
            import json as json_module

            content = json_module.dumps(proposal, ensure_ascii=False, indent=1)
            media_type = "application/json"
        filename = f"harmonia_{media_id[:8]}.{fmt}"
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
        return Response(content, mimetype=media_type, headers=headers)
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("harmony export failed")
        return error_response(str(exc), 500)
