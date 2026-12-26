"""Harmony annotations on the score and export (MusicXML / MuseScore .mscz).

The final reading is combined deterministically: human confirmations win per measure,
then the LLM reading, then the weighted script proposal. Chords are injected as
MusicXML ``<harmony>`` elements before the event at their time position, so both
Verovio and MuseScore render them above the staff.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import xml.etree.ElementTree as ET

from music21 import pitch as m21pitch

from .harmony import roman_and_function

PITCH_CLASSES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
CIFRA_RE = re.compile(
    r"^(?P<letter>[A-G])(?P<acc>[#b]?)(?P<quality>m7b5|dim7|m7|dim|aug|m|7|6|m6)?"
    r"(?:/(?P<bass_letter>[A-G])(?P<bass_acc>[#b]?))?$"
)
MUSICXML_KINDS = {
    "": "major",
    "m": "minor",
    "7": "dominant",
    "m7": "minor-seventh",
    "dim": "diminished",
    "dim7": "diminished-seventh",
    "m7b5": "half-diminished",
    "aug": "augmented",
    "6": "major-sixth",
    "m6": "minor-sixth",
}
SUPPORTED_KINDS = set(MUSICXML_KINDS)


class ExportError(RuntimeError):
    """Problem building or converting the annotated score."""


def _alter(acc: str) -> int:
    return {"#": 1, "b": -1}.get(acc or "", 0)


def _step_pc(letter: str, acc: str) -> int:
    return (PITCH_CLASSES[letter] + _alter(acc)) % 12


def parse_cifra(raw: Any) -> dict[str, Any]:
    """Parse a chord label from the closed vocabulary into its MusicXML components."""
    text = str(raw or "").strip().replace("♭", "b").replace("♯", "#").replace(" ", "")
    if re.match(r"^N\.?C\.?$", text):
        return {"cifra": "N.C.", "root_pc": None, "kind": None, "bass_pc": None}
    match = CIFRA_RE.match(text)
    if not match:
        raise ExportError(f"Cifra fora do vocabulário fechado: {text!r}")
    letter, acc = match.group("letter"), match.group("acc") or ""
    quality = match.group("quality") or ""
    bass_letter, bass_acc = match.group("bass_letter"), match.group("bass_acc") or ""
    if quality not in SUPPORTED_KINDS:
        raise ExportError(f"Cifra fora do vocabulário fechado: {text!r}")
    normalized = f"{letter}{acc or ''}{quality}"
    bass_pc = None
    bass_step = None
    if bass_letter:
        bass_pc = _step_pc(bass_letter, bass_acc)
        bass_step = bass_letter
        normalized += f"/{bass_letter}{bass_acc or ''}"
    return {
        "cifra": normalized,
        "root_pc": _step_pc(letter, acc),
        "root_step": letter,
        "root_alter": _alter(acc),
        "kind": quality,
        "kind_musicxml": MUSICXML_KINDS[quality],
        "bass_pc": bass_pc,
        "bass_step": bass_step,
        "bass_alter": _alter(bass_acc) if bass_letter else 0,
    }


def key_pc_and_mode(proposal: dict[str, Any]) -> tuple[int, str]:
    tonic = proposal.get("key_tonic")
    mode = proposal.get("key_mode") or "major"
    if isinstance(tonic, str) and tonic:
        try:
            pc = int(m21pitch.Pitch(tonic).pitchClass)
        except Exception:
            pc = 0
    else:
        pc = 0
    return pc, "minor" if str(mode).lower().startswith("min") else "major"


def annotate_cifra(
    raw: Any, tonic_pc: int, mode: str, *, grau: str | None = None, funcao: str | None = None, comentario: str | None = None
) -> dict[str, Any]:
    """Validate a chord label and derive grau/função when not supplied."""
    parsed = parse_cifra(raw)
    if parsed["cifra"] == "N.C.":
        return {"tempo": None, "cifra": "N.C.", "grau": "", "funcao": "", "comentario": comentario or ""}
    info = roman_and_function(parsed["root_pc"], parsed["kind"], parsed["bass_pc"], tonic_pc, mode)
    return {
        "tempo": None,
        "cifra": parsed["cifra"],
        "grau": (grau or info["roman"]).strip()[:24],
        "funcao": (funcao or info["function"]).strip().upper()[:1] if funcao else info["function"],
        "comentario": (comentario or "").strip()[:600],
    }


def _script_cifras(measure: dict[str, Any]) -> list[dict[str, Any]]:
    beatlen = float(measure.get("beatlen") or 1.0) or 1.0
    out: list[dict[str, Any]] = []
    for chord in measure.get("chords", []):
        tempo = int(round(float(chord.get("off", 0.0)) / beatlen))
        out.append(
            {
                "tempo": tempo,
                "cifra": chord.get("label"),
                "grau": chord.get("roman") or "",
                "funcao": chord.get("function") or "",
                "comentario": chord.get("function_note") or "",
            }
        )
    return out


def combine_reading(
    proposal: dict[str, Any],
    llm_data: dict[str, Any] | None = None,
    humana_measures: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Combine human confirmations > LLM reading > script proposal, per measure."""
    llm_by_idx = {m.get("indice"): m for m in (llm_data or {}).get("compassos", []) if m.get("indice") is not None}
    humana_by_idx = {
        m.get("indice"): m for m in (humana_measures or []) if m.get("confirmado") and m.get("indice") is not None
    }
    measures: list[dict[str, Any]] = []
    for measure in proposal.get("measures", []):
        idx = measure.get("idx")
        if idx in humana_by_idx:
            origem = "humana"
            cifras = [
                {
                    "tempo": int(c.get("tempo", 0)),
                    "cifra": c.get("cifra"),
                    "grau": c.get("grau") or "",
                    "funcao": c.get("funcao") or "",
                    "comentario": c.get("comentario") or "",
                }
                for c in humana_by_idx[idx].get("cifras", [])
            ]
            confirmado = True
        elif idx in llm_by_idx:
            origem = "llm"
            cifras = [
                {
                    "tempo": int(c.get("tempo", 0)),
                    "cifra": c.get("cifra"),
                    "grau": c.get("grau") or "",
                    "funcao": c.get("funcao") or "",
                    "comentario": c.get("comentario") or "",
                    "confianca": c.get("confianca"),
                    "alternativa": c.get("alternativa"),
                }
                for c in llm_by_idx[idx].get("cifras", [])
            ]
            confirmado = False
        else:
            origem = "script"
            cifras = _script_cifras(measure)
            confirmado = False
        cifras.sort(key=lambda c: c["tempo"])
        measures.append(
            {
                "indice": idx,
                "numero": measure.get("number"),
                "ts": measure.get("ts"),
                "beatlen": measure.get("beatlen"),
                "origem": origem,
                "confirmado": confirmado,
                "cifras": cifras,
            }
        )
    return {"key": proposal.get("key"), "measures": measures}


# -- MusicXML injection ------------------------------------------------------


def _load_xml_root(source: Path) -> ET.Element:
    try:
        if source.suffix.lower() == ".mxl":
            with zipfile.ZipFile(source) as archive:
                names = [
                    name
                    for name in archive.namelist()
                    if name.endswith(".xml") and not name.startswith("META-INF/")
                ]
                if not names:
                    raise ExportError("Ficheiro .mxl sem MusicXML no interior")
                return ET.fromstring(archive.read(names[0]))
        return ET.parse(source).getroot()
    except ET.ParseError as exc:
        raise ExportError(f"MusicXML inválido: {exc}") from None


def _build_harmony_element(parsed: dict[str, Any], offset_units: int) -> ET.Element:
    harmony = ET.Element("harmony")
    root = ET.SubElement(harmony, "root")
    ET.SubElement(root, "root-step").text = parsed["root_step"]
    if parsed["root_alter"]:
        ET.SubElement(root, "root-alter").text = str(parsed["root_alter"])
    ET.SubElement(harmony, "kind").text = parsed["kind_musicxml"]
    if parsed["bass_step"]:
        bass = ET.SubElement(harmony, "bass")
        ET.SubElement(bass, "bass-step").text = parsed["bass_step"]
        if parsed["bass_alter"]:
            ET.SubElement(bass, "bass-alter").text = str(parsed["bass_alter"])
    if offset_units > 0:
        ET.SubElement(harmony, "offset").text = str(int(offset_units))
    return harmony


def _event_positions(measure: ET.Element) -> tuple[list[tuple[int, int]], int]:
    """Return ([(child_index, position_units)], end_position) for one XML measure."""
    cursor = 0
    positions: list[tuple[int, int]] = []
    last_note_position: int | None = None
    for index, child in enumerate(list(measure)):
        tag = child.tag
        if tag == "note":
            duration_el = child.find("duration")
            duration = int(duration_el.text) if duration_el is not None and duration_el.text else 0
            if child.find("chord") is not None:
                positions.append((index, last_note_position if last_note_position is not None else cursor))
            else:
                positions.append((index, cursor))
                last_note_position = cursor
                cursor += duration
        elif tag == "backup":
            duration_el = child.find("duration")
            cursor -= int(duration_el.text) if duration_el is not None and duration_el.text else 0
            last_note_position = None
        elif tag == "forward":
            duration_el = child.find("duration")
            cursor += int(duration_el.text) if duration_el is not None and duration_el.text else 0
    return positions, cursor


def build_annotated_musicxml(source: Path, final_reading: dict[str, Any], part_index: int) -> bytes:
    """Insert <harmony> elements for the final reading into a copy of the source XML."""
    root = _load_xml_root(source)
    parts = root.findall("part")
    if part_index < 0 or part_index >= len(parts):
        raise ExportError(f"Índice de parte fora do intervalo: {part_index}")
    part = parts[part_index]
    xml_measures = part.findall("measure")
    if not xml_measures:
        raise ExportError("A parte escolhida não tem compassos")

    divisions = 1
    divisions_by_measure: list[int] = []
    for xml_measure in xml_measures:
        attributes = xml_measure.find("attributes")
        if attributes is not None:
            divisions_el = attributes.find("divisions")
            if divisions_el is not None and divisions_el.text:
                divisions = int(divisions_el.text)
        divisions_by_measure.append(divisions)

    per_measure_inserts: dict[int, dict[int, list[tuple[int, ET.Element]]]] = {}
    for measure in final_reading.get("measures", []):
        idx = measure.get("indice")
        if not isinstance(idx, int) or idx < 0 or idx >= len(xml_measures):
            continue
        cifras = [c for c in measure.get("cifras", []) if c.get("cifra") and c.get("cifra") != "N.C."]
        if not cifras:
            continue
        beatlen = float(measure.get("beatlen") or 1.0) or 1.0
        divisions_here = divisions_by_measure[idx]
        xml_measure = xml_measures[idx]
        positions, end_position = _event_positions(xml_measure)
        pending = per_measure_inserts.setdefault(idx, {})
        for cifra in sorted(cifras, key=lambda c: int(c.get("tempo", 0))):
            parsed = parse_cifra(cifra["cifra"])
            if parsed["cifra"] == "N.C.":
                continue
            target = int(round(int(cifra.get("tempo", 0)) * beatlen * divisions_here))
            insertion_index: int | None = None
            offset = 0
            for child_index, position in positions:
                if position >= target:
                    insertion_index = child_index
                    offset = target - position
                    break
            if insertion_index is None:
                insertion_index = len(list(xml_measure))
                offset = max(0, target - end_position)
            element = _build_harmony_element(parsed, offset)
            pending.setdefault(insertion_index, []).append((offset, element))

    for idx, pending in per_measure_inserts.items():
        xml_measure = xml_measures[idx]
        for insertion_index in sorted(pending.keys(), reverse=True):
            items = sorted(pending[insertion_index], key=lambda item: item[0])
            for k, (_offset, element) in enumerate(items):
                xml_measure.insert(insertion_index + k, element)

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


# -- MuseScore conversion ----------------------------------------------------


def find_musescore() -> str | None:
    env_binary = os.environ.get("MIAL_MUSESCORE_BIN")
    candidates = [env_binary] if env_binary else []
    candidates.extend(["mscore", "musescore", "mscore4", "musescore4"])
    for candidate in candidates:
        if not candidate:
            continue
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
        if Path(candidate).exists():
            return candidate
    return None


def convert_musicxml_to_mscz(xml_bytes: bytes, timeout: int = 180) -> bytes:
    binary = find_musescore()
    if not binary:
        raise ExportError(
            "MuseScore não encontrado (defina MIAL_MUSESCORE_BIN ou instale o mscore); use a exportação MusicXML."
        )
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        source = tmp_path / "harmonia.musicxml"
        target = tmp_path / "harmonia.mscz"
        source.write_bytes(xml_bytes)
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        if not env.get("DISPLAY") and Path("/tmp/.X11-unix/X0").exists():
            env["DISPLAY"] = ":0"
        try:
            completed = subprocess.run(
                [binary, "-o", str(target), str(source)],
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
                cwd=tmp,
            )
        except subprocess.TimeoutExpired:
            raise ExportError(f"Conversão MuseScore excedeu {timeout}s") from None
        except OSError as exc:
            raise ExportError(f"Não foi possível executar o MuseScore: {exc}") from None
        if completed.returncode != 0 or not target.exists():
            detail = (completed.stderr or completed.stdout or "").strip()[-400:]
            raise ExportError(f"Conversão MuseScore falhou (código {completed.returncode}): {detail}")
        return target.read_bytes()


__all__ = [
    "ExportError",
    "MUSICXML_KINDS",
    "annotate_cifra",
    "build_annotated_musicxml",
    "combine_reading",
    "convert_musicxml_to_mscz",
    "find_musescore",
    "key_pc_and_mode",
    "parse_cifra",
]
