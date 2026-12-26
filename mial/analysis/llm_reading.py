"""Structured reading returned by the LLM, validated against the closed vocabulary.

The model never writes free-form analysis: it returns one JSON object with, per measure,
a list of chord readings (cifra, grau, função, comentário, alternativa, confiança).
Everything that enters the `llm` state passes through here.
"""

from __future__ import annotations

import json
import re
from typing import Any

CIFRA_PATTERN = re.compile(
    r"^(?:N\.C\.|NC|[A-G][#b]?(?:m7b5|dim7|m7|dim|aug|m|7|6|m6)?(?:/[A-G][#b]?)?)$"
)
FUNCTIONS = ("T", "S", "D")
MAX_CIFRAS_PER_MEASURE = 64
MAX_COMMENT_CHARS = 600


class ReadingError(ValueError):
    """The model's answer is not valid JSON or breaks the reading protocol."""


def _strip_code_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*\n?", "", cleaned)
        cleaned = re.sub(r"\n?```\s*$", "", cleaned)
    return cleaned.strip()


def parse_llm_json(text: str) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip():
        raise ReadingError("O modelo devolveu uma resposta vazia.")
    cleaned = _strip_code_fences(text)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ReadingError("A resposta do modelo não contém um objeto JSON.")
    snippet = cleaned[start : end + 1]
    try:
        payload = json.loads(snippet)
    except json.JSONDecodeError as exc:
        raise ReadingError(f"JSON inválido na resposta do modelo: {exc.msg} (posição {exc.pos}).") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("compassos"), list):
        raise ReadingError("A resposta do modelo não segue o esquema pedido ('compassos' em falta).")
    return payload


def _normalize_cifra(raw: Any, measure_ref: str) -> str:
    cifra = str(raw or "").strip()
    cifra = cifra.replace("♭", "b").replace("♯", "#").replace(" ", "")
    cifra = re.sub(r"^N\.?C\.?$", "N.C.", cifra)
    if not cifra or not CIFRA_PATTERN.match(cifra):
        raise ReadingError(
            f"Cifra fora do vocabulário fechado: {cifra!r} (compasso {measure_ref})."
        )
    return cifra


def validate_reading(
    payload: dict[str, Any],
    report: dict[str, Any],
    allowed_indexes: set[int],
) -> dict[str, Any]:
    """Validate and normalise a model answer restricted to ``allowed_indexes``."""
    measures_by_idx = {m["idx"]: m for m in report.get("measures", [])}
    allowed = set(allowed_indexes)
    if not allowed:
        raise ReadingError("Nenhum compasso no intervalo do relatório.")

    raw_measures = payload.get("compassos")
    if not isinstance(raw_measures, list):
        raise ReadingError("'compassos' tem de ser uma lista.")

    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    for item in raw_measures:
        if not isinstance(item, dict):
            raise ReadingError("Cada compasso tem de ser um objeto JSON.")
        raw_idx = item.get("indice")
        try:
            idx = int(raw_idx)
        except (TypeError, ValueError):
            raise ReadingError(f"Compasso sem 'indice' válido: {raw_idx!r}.") from None
        if idx not in measures_by_idx:
            raise ReadingError(f"Compasso com índice desconhecido: {idx}.")
        if idx not in allowed:
            raise ReadingError(f"Compasso {idx} está fora do intervalo pedido neste relatório.")
        if idx in seen:
            raise ReadingError(f"Compasso {idx} aparece mais de uma vez.")
        measure = measures_by_idx[idx]
        beats = measure.get("beats", [])
        beat_count = max(1, len(beats))

        raw_cifras = item.get("cifras")
        if raw_cifras is None:
            raw_cifras = []
        if not isinstance(raw_cifras, list):
            raise ReadingError(f"'cifras' do compasso {idx} tem de ser uma lista.")
        if len(raw_cifras) > MAX_CIFRAS_PER_MEASURE:
            raise ReadingError(f"Demasiadas cifras no compasso {idx}.")

        cifras: list[dict[str, Any]] = []
        seen_tempos: set[int] = set()
        for raw in raw_cifras:
            if not isinstance(raw, dict):
                raise ReadingError(f"Cifra inválida no compasso {idx}.")
            try:
                tempo = int(raw.get("tempo"))
            except (TypeError, ValueError):
                raise ReadingError(f"Cifra sem 'tempo' válido no compasso {idx}: {raw.get('tempo')!r}.") from None
            if tempo < 0 or tempo >= beat_count:
                raise ReadingError(
                    f"Tempo {tempo} fora do compasso {idx} (tem {beat_count} tempos)."
                )
            if tempo in seen_tempos:
                raise ReadingError(f"Tempo {tempo} repetido no compasso {idx}.")
            cifra = _normalize_cifra(raw.get("cifra"), str(idx))
            grau = str(raw.get("grau") or "").strip()
            if not grau or len(grau) > 24:
                raise ReadingError(f"Grau em falta ou demasiado longo no compasso {idx}, tempo {tempo}.")
            funcao = str(raw.get("funcao") or "").strip().upper()
            if funcao not in FUNCTIONS:
                raise ReadingError(
                    f"Função inválida no compasso {idx}, tempo {tempo}: {raw.get('funcao')!r} (T/S/D)."
                )
            comentario = str(raw.get("comentario") or "").strip()[:MAX_COMMENT_CHARS]
            alternativa = raw.get("alternativa")
            if alternativa is not None:
                alternativa = str(alternativa).strip()[:200] or None
            try:
                confianca = float(raw.get("confianca", 0.5))
            except (TypeError, ValueError):
                confianca = 0.5
            confianca = max(0.0, min(1.0, confianca))
            cifras.append(
                {
                    "tempo": tempo,
                    "cifra": cifra,
                    "grau": grau,
                    "funcao": funcao,
                    "comentario": comentario,
                    "alternativa": alternativa,
                    "confianca": round(confianca, 2),
                }
            )
            seen_tempos.add(tempo)

        if not cifras and any((b.get("naive") or b.get("weights")) for b in beats):
            raise ReadingError(f"O compasso {idx} tem notas mas não trouxe cifras.")
        cifras.sort(key=lambda c: c["tempo"])

        tonalidade = item.get("tonalidade")
        tonalidade = str(tonalidade).strip()[:80] or None if tonalidade is not None else None
        numero = item.get("numero")
        try:
            numero_out: Any = int(numero)
        except (TypeError, ValueError):
            numero_out = measure.get("number")
        out.append({"indice": idx, "numero": numero_out, "tonalidade": tonalidade, "cifras": cifras})
        seen.add(idx)

    missing = sorted(allowed - seen)
    if missing:
        raise ReadingError(f"Compassos em falta na resposta do modelo: {missing}.")
    out.sort(key=lambda m: measures_by_idx[m["indice"]].get("idx", 0))
    return {"compassos": out}


def chunk_measure_indexes(report: dict[str, Any], max_chars: int = 7000) -> list[list[int]]:
    """Split measures into chunks whose rendered Markdown stays under max_chars."""
    from .report import render_harmony_report

    measures = report.get("measures", [])
    if not measures:
        return []
    full = render_harmony_report(report)
    if len(full) <= max_chars:
        return [[m["idx"] for m in measures]]

    chunks: list[list[int]] = []
    current: list[int] = []
    for measure in measures:
        candidate = current + [measure["idx"]]
        size = len(render_harmony_report(report, measure_indexes=candidate))
        if current and size > max_chars:
            chunks.append(current)
            current = [measure["idx"]]
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


__all__ = [
    "CIFRA_PATTERN",
    "ReadingError",
    "chunk_measure_indexes",
    "parse_llm_json",
    "validate_reading",
]
