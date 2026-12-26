"""Harmony reading endpoints (four-state method: naive / script / llm / human)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import Blueprint, Response, current_app, jsonify

from ..ai import AIError, chat_completion
from ..analysis.harmony import HarmonyError, analyse_harmony, flat_script_chords, role_for
from ..analysis.llm_reading import (
    ReadingError,
    chunk_measure_indexes,
    parse_llm_json,
    validate_reading,
)
from ..analysis.preflight import run_preflight
from ..analysis.report import (
    PROMPT_FILENAME,
    build_harmony_report,
    clean_context,
    load_prompt_template,
    render_harmony_report,
    report_hash,
)
from ..analysis.score_export import (
    ExportError,
    annotate_cifra,
    build_annotated_musicxml,
    combine_reading,
    convert_musicxml_to_mscz,
    key_pc_and_mode,
    parse_cifra,
)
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


def _require_script_state(media_id: str) -> dict[str, Any] | None:
    states = _analyses().load(media_id).get("states", {})
    script_state = states.get("script")
    if not script_state or not script_state.get("data"):
        return None
    return script_state


def _report_for(media_id: str, data: dict[str, Any]) -> tuple[dict[str, Any], str, dict[str, Any]]:
    meta = _media().get_meta(media_id) or {}
    script_state = _require_script_state(media_id)
    if script_state is None:
        raise LookupError
    context = clean_context(data.get("context")) if "context" in data else _analyses().get_context(media_id)
    if "context" in data:
        _analyses().set_context(media_id, context)
    report = build_harmony_report(
        script_state["data"],
        (script_state.get("meta") or {}).get("preflight"),
        context,
        title=meta.get("title"),
        media_id=media_id,
    )
    return report, report_hash(report), context


@bp.route("/api/harmony/report", methods=["POST"])
def harmony_report() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        try:
            report, digest, context = _report_for(media_id, data)
        except LookupError:
            return error_response("Ainda não há proposta guardada para este ficheiro", 404)
        return jsonify(
            {
                "report": report,
                "markdown": render_harmony_report(report),
                "hash": digest,
                "context": context,
            }
        )
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("harmony report failed")
        return error_response(str(exc), 500)


def _run_llm_read(
    config: Any,
    agent_type: str,
    report: dict[str, Any],
    template: str,
    human_block_for: Any = None,
) -> tuple[list[dict[str, Any]], int]:
    """Ask the model for the structured reading, chunked and validated per interval."""
    chunks = chunk_measure_indexes(report)
    call_counter = {"count": 0}

    def read_indexes(indexes: list[int]) -> list[dict[str, Any]]:
        markdown = render_harmony_report(report, measure_indexes=indexes)
        suffix = ""
        if human_block_for is not None:
            block = human_block_for(indexes)
            if block:
                suffix = "\n" + block
        user_content = (
            f"Relatório factual (compassos com índice {indexes[0]} a {indexes[-1]}):\n\n"
            f"{markdown}\n"
            "Responde apenas com o JSON pedido, para os compassos deste relatório." + suffix
        )
        call_counter["count"] += 1
        raw = chat_completion(
            config,
            agent_type,
            [
                {"role": "system", "content": template},
                {"role": "user", "content": user_content},
            ],
            temperature=0.1,
            max_tokens=16000,
        )
        if not (raw or "").strip():
            # Thinking models can spend the whole token budget on reasoning and
            # return an empty answer; split the interval and retry.
            if len(indexes) > 1:
                middle = len(indexes) // 2
                return read_indexes(indexes[:middle]) + read_indexes(indexes[middle:])
            raise ReadingError(
                f"O modelo devolveu uma resposta vazia para o compasso índice {indexes[0]} "
                "(orçamento de tokens esgotado pelo raciocínio do modelo?)."
            )
        payload = parse_llm_json(raw)
        return validate_reading(payload, report, set(indexes))["compassos"]

    merged: list[dict[str, Any]] = []
    for indexes in chunks:
        merged.extend(read_indexes(indexes))
    merged.sort(key=lambda item: item["indice"])
    return merged, call_counter["count"]


def _llm_agent_settings(data: dict[str, Any]) -> tuple[str, Any, str] | tuple[None, Any, None]:
    agent_type = str(data.get("agent_type") or "remote").lower()
    if agent_type not in ("remote", "local"):
        raise HarmonyError("agent_type inválido (use 'remote' ou 'local')")
    config = current_app.extensions["mial_config"]
    settings = config.ai_settings(agent_type)
    model = (settings.get("model") or "").strip()
    return agent_type, config, model


@bp.route("/api/harmony/llm-reading", methods=["POST"])
def harmony_llm_reading() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        try:
            report, digest, _context = _report_for(media_id, data)
        except LookupError:
            return error_response("Ainda não há proposta guardada para este ficheiro", 404)

        agent_type, config, model = _llm_agent_settings(data)
        if not model:
            return error_response("Modelo não configurado para o agente escolhido", 400)

        template, prompt_version, prompt_digest = load_prompt_template()
        merged, calls = _run_llm_read(config, agent_type, report, template)

        reading = {"method": "llm", "key": report.get("key"), "compassos": merged}
        meta = {
            "source": "music21+LLM (proposta do modelo; aguarda revisão humana)",
            "model": model,
            "agent_type": agent_type,
            "prompt_file": f"config/prompts/{PROMPT_FILENAME}",
            "prompt_version": prompt_version,
            "prompt_hash": prompt_digest,
            "report_hash": digest,
            "chunks": calls,
            "temperature": 0.1,
            "context": report.get("context") or {},
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        _analyses().save_state(media_id, "llm", reading, meta=meta)
        return jsonify({"reading": reading, "meta": meta, "report_hash": digest})
    except HarmonyError as exc:
        return error_response(str(exc), 400)
    except ReadingError as exc:
        return error_response(f"Resposta do modelo inválida: {exc}", 502)
    except AIError as exc:
        return error_response(str(exc), 400)
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("harmony llm reading failed")
        return error_response(str(exc), 500)


@bp.route("/api/harmony/llm-correction", methods=["POST"])
def harmony_llm_correction() -> Any:
    """Re-run the LLM reading keeping the researcher's confirmed measures fixed."""
    try:
        data = json_body()
        media_id = media_id_from(data)
        try:
            report, digest, _context = _report_for(media_id, data)
        except LookupError:
            return error_response("Ainda não há proposta guardada para este ficheiro", 404)

        humana_state = _analyses().get_state(media_id, "humana")
        humana_measures = [
            m
            for m in ((humana_state or {}).get("data") or {}).get("measures", [])
            if m.get("confirmado")
        ]
        humana_by_idx = {m["indice"]: m for m in humana_measures}
        if not humana_by_idx:
            return error_response(
                "Confirme pelo menos um compasso na revisão humana antes de pedir a correção ao LLM", 400
            )

        agent_type, config, model = _llm_agent_settings(data)
        if not model:
            return error_response("Modelo não configurado para o agente escolhido", 400)

        def human_block(indexes: list[int]) -> str:
            lines: list[str] = []
            for index in indexes:
                entry = humana_by_idx.get(index)
                if not entry:
                    continue
                parts = []
                for cifra in entry.get("cifras", []):
                    parts.append(
                        f"t{int(cifra.get('tempo', 0)) + 1} {cifra.get('cifra')} → grau "
                        f"{cifra.get('grau') or '?'}, função {cifra.get('funcao') or '?'}"
                    )
                lines.append(
                    f"- Compasso índice {index} (n.º {entry.get('numero')}): "
                    + ("; ".join(parts) if parts else "sem cifra (N.C.)")
                )
            if not lines:
                return ""
            return (
                "## Leituras confirmadas pelo investigador (obrigatórias)\n"
                "Mantém estas leituras exatamente (cifra, grau e função) e revê ou completa os restantes "
                "compassos deste relatório:\n" + "\n".join(lines)
            )

        template, prompt_version, prompt_digest = load_prompt_template()
        merged, calls = _run_llm_read(config, agent_type, report, template, human_block_for=human_block)

        for measure in merged:
            entry = humana_by_idx.get(measure["indice"])
            if entry is None:
                continue
            measure["cifras"] = [
                {
                    "tempo": int(cifra.get("tempo", 0)),
                    "cifra": cifra.get("cifra"),
                    "grau": cifra.get("grau") or "",
                    "funcao": cifra.get("funcao") or "",
                    "comentario": cifra.get("comentario") or "",
                    "alternativa": None,
                    "confianca": 1.0,
                }
                for cifra in entry.get("cifras", [])
            ]
            measure["tonalidade"] = report.get("key")

        humana_digest = hashlib.sha256(
            json.dumps(humana_measures, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        reading = {"method": "llm", "key": report.get("key"), "compassos": merged}
        meta = {
            "source": "music21+LLM (correção com leituras confirmadas pelo investigador)",
            "correction": True,
            "confirmed_measures": len(humana_by_idx),
            "humana_hash": humana_digest,
            "model": model,
            "agent_type": agent_type,
            "prompt_file": f"config/prompts/{PROMPT_FILENAME}",
            "prompt_version": prompt_version,
            "prompt_hash": prompt_digest,
            "report_hash": digest,
            "chunks": calls,
            "temperature": 0.1,
            "context": report.get("context") or {},
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        _analyses().save_state(media_id, "llm", reading, meta=meta)
        return jsonify({"reading": reading, "meta": meta, "report_hash": digest})
    except HarmonyError as exc:
        return error_response(str(exc), 400)
    except ReadingError as exc:
        return error_response(f"Resposta do modelo inválida: {exc}", 502)
    except AIError as exc:
        return error_response(str(exc), 400)
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("harmony llm correction failed")
        return error_response(str(exc), 500)


# -- human revision, final reading and score export --------------------------


@bp.route("/api/harmony/revision", methods=["POST"])
def harmony_revision() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        script_state = _require_script_state(media_id)
        if script_state is None:
            return error_response("Ainda não há proposta guardada para este ficheiro", 404)
        proposal = script_state["data"]
        tonic_pc, mode = key_pc_and_mode(proposal)
        measures_by_idx = {m["idx"]: m for m in proposal.get("measures", [])}

        current = _analyses().get_state(media_id, "humana")
        humana = (current or {}).get("data") or {"method": "humana", "key": proposal.get("key"), "measures": []}
        humane_by_idx = {
            m["indice"]: m for m in humana.get("measures", []) if m.get("indice") is not None
        }

        entries: list[Any] = []
        if isinstance(data.get("measures"), list):
            entries.extend(data["measures"])
        elif isinstance(data.get("measure"), dict):
            entries.append(data["measure"])
        elif "indice" in data:
            entries.append(data)
        if not entries:
            return error_response("Sem passos de revisão no pedido", 400)

        for entry in entries:
            if not isinstance(entry, dict):
                return error_response("Entrada de revisão inválida", 400)
            try:
                idx = int(entry.get("indice"))
            except (TypeError, ValueError):
                return error_response("indice inválido", 400)
            if idx not in measures_by_idx:
                return error_response(f"Compasso desconhecido: {idx}", 400)
            if entry.get("confirmado") is False:
                humane_by_idx.pop(idx, None)
                continue
            measure = measures_by_idx[idx]
            beat_count = max(1, len(measure.get("beats", [])))
            raw_cifras = entry.get("cifras") or []
            if not isinstance(raw_cifras, list):
                return error_response("cifras deve ser uma lista", 400)
            cifras: list[dict[str, Any]] = []
            seen: set[int] = set()
            for raw in raw_cifras:
                if not isinstance(raw, dict):
                    return error_response("Cifra inválida", 400)
                try:
                    tempo = int(raw.get("tempo"))
                except (TypeError, ValueError):
                    return error_response("tempo inválido", 400)
                if tempo < 0 or tempo >= beat_count:
                    return error_response(f"Tempo {tempo} fora do compasso {idx} ({beat_count} tempos)", 400)
                if tempo in seen:
                    return error_response(f"Tempo {tempo} repetido no compasso {idx}", 400)
                try:
                    annotated = annotate_cifra(
                        raw.get("cifra"),
                        tonic_pc,
                        mode,
                        grau=raw.get("grau"),
                        funcao=raw.get("funcao"),
                        comentario=raw.get("comentario"),
                    )
                except ExportError as exc:
                    return error_response(str(exc), 400)
                if annotated["cifra"] == "N.C.":
                    continue
                if annotated["funcao"] not in ("T", "S", "D"):
                    return error_response("Função inválida (use T, S ou D)", 400)
                cifras.append(
                    {
                        "tempo": tempo,
                        "cifra": annotated["cifra"],
                        "grau": annotated["grau"],
                        "funcao": annotated["funcao"],
                        "comentario": annotated["comentario"],
                    }
                )
                seen.add(tempo)
            cifras.sort(key=lambda c: c["tempo"])
            humane_by_idx[idx] = {
                "indice": idx,
                "numero": measure.get("number"),
                "confirmado": True,
                "cifras": cifras,
            }

        humana_data = {
            "method": "humana",
            "key": proposal.get("key"),
            "measures": sorted(humane_by_idx.values(), key=lambda m: m["indice"]),
        }
        _analyses().save_state(
            media_id, "humana", humana_data, meta={"source": "revisão humana (folha de revisão)"}
        )
        states = _analyses().load(media_id).get("states", {})
        final = combine_reading(
            proposal,
            (states.get("llm") or {}).get("data"),
            humana_data["measures"],
        )
        return jsonify({"humana": humana_data, "final": final})
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("harmony revision failed")
        return error_response(str(exc), 500)


@bp.route("/api/harmony/final-reading", methods=["POST"])
def harmony_final_reading() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        script_state = _require_script_state(media_id)
        if script_state is None:
            return error_response("Ainda não há proposta guardada para este ficheiro", 404)
        states = _analyses().load(media_id).get("states", {})
        humana_data = (states.get("humana") or {}).get("data")
        final = combine_reading(
            script_state["data"],
            (states.get("llm") or {}).get("data"),
            (humana_data or {}).get("measures") if humana_data else None,
        )
        return jsonify({"final": final, "humana": humana_data or {"method": "humana", "measures": []}})
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("harmony final reading failed")
        return error_response(str(exc), 500)


@bp.route("/api/harmony/annotated-score", methods=["POST"])
def harmony_annotated_score() -> Any:
    """Return the score engraved with the harmony layer (final reading + optional draft)."""
    try:
        data = json_body()
        media_id = media_id_from(data)
        script_state = _require_script_state(media_id)
        if script_state is None:
            return error_response("Ainda não há proposta guardada para este ficheiro", 404)
        scope = str(data.get("scope") or "full").lower()
        if scope not in ("full", "part"):
            return error_response("scope inválido (use 'full' ou 'part')", 400)

        states = _analyses().load(media_id).get("states", {})
        humana_data = (states.get("humana") or {}).get("data")
        final = combine_reading(
            script_state["data"],
            (states.get("llm") or {}).get("data"),
            (humana_data or {}).get("measures") if humana_data else None,
        )
        measures_by_idx = {m["indice"]: m for m in final.get("measures", [])}

        draft = data.get("draft")
        if isinstance(draft, list):
            for entry in draft:
                if not isinstance(entry, dict):
                    return error_response("Rascunho inválido", 400)
                try:
                    idx = int(entry.get("indice"))
                except (TypeError, ValueError):
                    return error_response("Rascunho com índice inválido", 400)
                target = measures_by_idx.get(idx)
                if target is None:
                    continue
                cifras: list[dict[str, Any]] = []
                for raw in entry.get("cifras") or []:
                    if not isinstance(raw, dict):
                        return error_response("Rascunho com cifra inválida", 400)
                    try:
                        tempo = int(raw.get("tempo"))
                        parsed = parse_cifra(raw.get("cifra"))
                    except (TypeError, ValueError, ExportError) as exc:
                        return error_response(str(exc), 400)
                    if tempo < 0 or tempo > 32:
                        return error_response("Tempo inválido no rascunho", 400)
                    if parsed["cifra"] == "N.C.":
                        continue
                    cifras.append({"tempo": tempo, "cifra": parsed["cifra"], "grau": "", "funcao": "", "comentario": ""})
                cifras.sort(key=lambda c: c["tempo"])
                target["cifras"] = cifras

        preflight = (script_state.get("meta") or {}).get("preflight") or {}
        part_index = data.get("part_index")
        if part_index is None:
            part_index = (preflight.get("leading_line") or {}).get("part_index", 0)
        try:
            part_index = int(part_index)
        except (TypeError, ValueError):
            return error_response("part_index inválido", 400)
        score = score_for(media_id)
        if part_index < 0 or part_index >= len(score.parts):
            return error_response("part_index fora do intervalo", 400)

        try:
            xml_bytes = build_annotated_musicxml(_media().get_path(media_id), final, part_index)
            if scope == "part":
                xml_bytes = _filter_xml_to_part(xml_bytes, part_index)
        except ExportError as exc:
            return error_response(str(exc), 400)
        return jsonify(
            {
                "musicxml": xml_bytes.decode("utf-8", errors="replace"),
                "scope": scope,
                "part_index": part_index,
                "part_name": part_name(score, part_index),
                "measures": len(final.get("measures", [])),
            }
        )
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("harmony annotated-score failed")
        return error_response(str(exc), 500)


def _filter_xml_to_part(xml_bytes: bytes, part_index: int) -> bytes:
    """Keep only the chosen part in an annotated MusicXML (for single-line engraving)."""
    root = ET.fromstring(xml_bytes)
    parts = root.findall("part")
    if part_index < 0 or part_index >= len(parts):
        raise ExportError("Índice de parte fora do intervalo")
    target = parts[part_index]
    keep_id = target.get("id")
    for part in parts:
        if part is not target:
            root.remove(part)
    part_list = root.find("part-list")
    if part_list is not None:
        for child in list(part_list):
            if child.tag == "score-part":
                if child.get("id") != keep_id:
                    part_list.remove(child)
            elif child.tag == "part-group":
                part_list.remove(child)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


@bp.route("/api/harmony/export-score", methods=["POST"])
def harmony_export_score() -> Any:
    try:
        data = json_body()
        media_id = media_id_from(data)
        fmt = str(data.get("format") or "musicxml").lower()
        if fmt not in ("musicxml", "mscz"):
            return error_response("Formato inválido. Use 'musicxml' ou 'mscz'.", 400)
        script_state = _require_script_state(media_id)
        if script_state is None:
            return error_response("Ainda não há proposta guardada para este ficheiro", 404)

        states = _analyses().load(media_id).get("states", {})
        humana_data = (states.get("humana") or {}).get("data")
        final = combine_reading(
            script_state["data"],
            (states.get("llm") or {}).get("data"),
            (humana_data or {}).get("measures") if humana_data else None,
        )
        preflight = (script_state.get("meta") or {}).get("preflight") or {}
        part_index = data.get("part_index")
        if part_index is None:
            part_index = (preflight.get("leading_line") or {}).get("part_index", 0)
        try:
            part_index = int(part_index)
        except (TypeError, ValueError):
            return error_response("part_index inválido", 400)
        score = score_for(media_id)
        if part_index < 0 or part_index >= len(score.parts):
            return error_response("part_index fora do intervalo", 400)

        meta_upload = _media().get_meta(media_id) or {}
        stem = Path(meta_upload.get("original_name") or "partitura.musicxml").stem
        stem = "".join(ch for ch in stem if ch.isalnum() or ch in "-_. ").strip() or "partitura"
        try:
            xml_bytes = build_annotated_musicxml(_media().get_path(media_id), final, part_index)
            if fmt == "mscz":
                content = convert_musicxml_to_mscz(xml_bytes)
                filename, mimetype = f"{stem}_harmonia.mscz", "application/zip"
            else:
                content, filename, mimetype = xml_bytes, f"{stem}_harmonia.musicxml", "application/xml"
        except ExportError as exc:
            return error_response(str(exc), 400)
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
        return Response(content, mimetype=mimetype, headers=headers)
    except UploadError as exc:
        return error_response(exc.message, exc.status_code)
    except Exception as exc:
        logger.exception("harmony export-score failed")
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
