"""Factual report for the music21+LLM harmony reading (thesis §2.5.4).

The report is the only thing the language model sees: it never receives the MusicXML.
It is built deterministically from the stored proposal (`music21 sob script`) and the
pre-reading, and is hashed so that the reading can always be traced back to the exact
report that produced it.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from ..config import PROJECT_ROOT

PROMPTS_DIR = PROJECT_ROOT / "config" / "prompts"
PROMPT_FILENAME = "harmony_reading.md"
CONTEXT_FIELDS = ("obra", "ato_cena", "genero_funcao", "personagens_vozes", "contexto_dramatico")
CONTEXT_LABELS = {
    "obra": "Obra",
    "ato_cena": "Ato/cena",
    "genero_funcao": "Género/função",
    "personagens_vozes": "Personagens/vozes",
    "contexto_dramatico": "Contexto dramático",
}
MAX_CONTEXT_CHARS = 600
_VERSION_RE = re.compile(r"<!--\s*harmony-reading\s+(v\d+)\s*-->")


def clean_context(raw: Any) -> dict[str, str]:
    """Keep only known context fields, trimmed and bounded."""
    if not isinstance(raw, dict):
        return {}
    context: dict[str, str] = {}
    for field in CONTEXT_FIELDS:
        value = raw.get(field)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            context[field] = text[:MAX_CONTEXT_CHARS]
    return context


def build_harmony_report(
    proposal: dict[str, Any],
    preflight: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
    *,
    title: str | None = None,
    media_id: str | None = None,
) -> dict[str, Any]:
    preflight = preflight or {}
    leading = (preflight.get("leading_line") or {}).get("part_name")
    time_unit = (preflight.get("time_unit") or {}).get("label")
    measures: list[dict[str, Any]] = []
    for measure in proposal.get("measures", []):
        beats = []
        for beat in measure.get("beats", []):
            beats.append(
                {
                    "beat": beat.get("beat"),
                    "offset": beat.get("off"),
                    "melody": list(beat.get("melody") or []),
                    "accompaniment": list(beat.get("accompaniment") or []),
                    "bass": beat.get("bass"),
                    "weights": dict(beat.get("w") or {}),
                    "naive": beat.get("naive") or "",
                    "script_label": beat.get("script_label"),
                    "candidates": [
                        {"label": candidate.get("label"), "score": candidate.get("score")}
                        for candidate in (beat.get("candidates") or [])
                    ],
                }
            )
        measures.append(
            {
                "idx": measure.get("idx"),
                "number": measure.get("number"),
                "ts": measure.get("ts"),
                "beatlen": measure.get("beatlen"),
                "script_chords": [
                    {
                        "offset": chord.get("off"),
                        "label": chord.get("label"),
                        "roman": chord.get("roman"),
                        "function": chord.get("function"),
                        "score": chord.get("score"),
                    }
                    for chord in measure.get("chords", [])
                ],
                "beats": beats,
            }
        )
    return {
        "title": title or "Partitura",
        "media_id": media_id,
        "key": proposal.get("key"),
        "key_tonic": proposal.get("key_tonic"),
        "key_mode": proposal.get("key_mode"),
        "time_unit": time_unit,
        "leading_line": leading,
        "roles": [
            {"name": role.get("name"), "role": role.get("role")}
            for role in proposal.get("roles", [])
        ],
        "context": clean_context(context),
        "measures": measures,
    }


def report_hash(report: dict[str, Any]) -> str:
    canonical = json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def render_harmony_report(report: dict[str, Any], measure_indexes: list[int] | None = None) -> str:
    """Render the report as compact Markdown for the model (optionally a subset of measures)."""
    selected = report.get("measures", [])
    if measure_indexes is not None:
        wanted = set(measure_indexes)
        selected = [m for m in selected if m.get("idx") in wanted]
    lines: list[str] = [f"# Relatório factual — {report.get('title') or 'Partitura'}"]
    lines.append("")
    lines.append(f"- Tonalidade detectada (music21): {report.get('key') or '—'}")
    if report.get("time_unit"):
        lines.append(f"- Fórmula inicial: {report['time_unit']}")
    if report.get("leading_line"):
        lines.append(f"- Linha condutora sugerida: {report['leading_line']}")
    roles = report.get("roles") or []
    if roles:
        role_names = {"mel": "melodia", "inner": "interior", "bass": "baixo"}
        lines.append(
            "- Partes: "
            + "; ".join(f"{r.get('name')} ({role_names.get(r.get('role'), r.get('role'))})" for r in roles)
        )
    context = report.get("context") or {}
    for field in CONTEXT_FIELDS:
        if context.get(field):
            lines.append(f"- {CONTEXT_LABELS[field]}: {context[field]}")
    if selected:
        lines.append(
            f"- Intervalo deste relatório: {len(selected)} compasso(s), do índice "
            f"{selected[0].get('idx')} ao índice {selected[-1].get('idx')}"
        )
    for measure in selected:
        lines.append("")
        lines.append(
            f"## Compasso {measure.get('number')} (índice {measure.get('idx')}; fórmula {measure.get('ts')})"
        )
        for beat in measure.get("beats", []):
            melody = " ".join(beat.get("melody") or []) or "—"
            accompaniment = " ".join(beat.get("accompaniment") or []) or "—"
            weights = ", ".join(f"{name}:{value}" for name, value in (beat.get("weights") or {}).items())
            candidates = ", ".join(
                f"{c['label']}({c['score']})" for c in (beat.get("candidates") or []) if c.get("label")
            )
            lines.append(
                f"t{int(beat.get('beat', 0)) + 1} [melodia: {melody}] {{acompanhamento: {accompaniment}}} "
                f"baixo={beat.get('bass') or '—'} pesos={{{weights or '—'}}} "
                f"ingénuo={beat.get('naive') or '—'} candidatos={candidates or '—'}"
            )
        chords = "; ".join(
            f"{chord.get('offset'):g}: {chord.get('label')} {chord.get('roman') or ''} "
            f"{chord.get('function') or ''}".rstrip()
            for chord in measure.get("script_chords", [])
        )
        lines.append(f"proposta do script: {chords or '—'}")
    return "\n".join(lines) + "\n"


def load_prompt_template(filename: str = PROMPT_FILENAME) -> tuple[str, str, str]:
    """Return (text, version, sha256) of a prompt template under config/prompts."""
    path = PROMPTS_DIR / filename
    text = path.read_text(encoding="utf-8")
    match = _VERSION_RE.search(text)
    version = match.group(1) if match else "v1"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return text, version, digest


__all__ = [
    "CONTEXT_FIELDS",
    "PROMPT_FILENAME",
    "PROMPTS_DIR",
    "build_harmony_report",
    "clean_context",
    "load_prompt_template",
    "render_harmony_report",
    "report_hash",
]
