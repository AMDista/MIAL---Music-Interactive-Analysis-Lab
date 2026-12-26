"""Pré-leitura de uma partitura: decisões que precedem a medição (Anexo J da tese).

Regras:
- altura de leitura pela armação de cada pauta (todas iguais ⇒ altura de concerto;
  diferentes ⇒ altura escrita, com partes transpositoras);
- linha condutora pela coincidência entre partes nos primeiros 80 sons (limiar 80 %;
  empate pela parte mais aguda);
- unidade de tempo pela fórmula de compasso (compassos compostos ⇒ tempo com ponto);
- proveniência pelo campo ``software`` do MusicXML (OMR assinalado).
"""

from __future__ import annotations

import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from music21 import key as m21key
from music21 import meter, note

from ..score import part_name

OMR_MARKERS = ("photoscore", "smartscore", "audiveris", "omr", "scan", "scan-score")
SAMPLE_NOTES = 80
COINCIDENCE_THRESHOLD = 0.80


def _xml_root(path: Path) -> ET.Element | None:
    path = Path(path)
    try:
        if path.suffix.lower() == ".mxl":
            with zipfile.ZipFile(path) as archive:
                names = [
                    name
                    for name in archive.namelist()
                    if name.endswith(".xml") and not name.startswith("META-INF/")
                ]
                if not names:
                    return None
                return ET.fromstring(archive.read(names[0]))
        return ET.parse(path).getroot()
    except Exception:
        return None


def read_provenance(path: Path, filename: str) -> dict[str, Any]:
    """Read software/transpose information directly from the MusicXML file."""
    software: list[str] = []
    transpose_elements = 0
    root = _xml_root(path)
    if root is not None:
        for element in root.findall(".//identification/encoding/software"):
            text = (element.text or "").strip()
            if text:
                software.append(text)
        for part in root.findall("part"):
            if part.find(".//transpose") is not None:
                transpose_elements += 1
    haystack = " ".join(software).lower() + " " + filename.lower()
    omr = any(marker in haystack for marker in OMR_MARKERS)
    return {"software": software, "xml_transpose_count": transpose_elements, "omr_suspect": omr}


def _first_fifths(part: Any) -> int:
    for signature in part.flatten().getElementsByClass(m21key.KeySignature):
        return int(getattr(signature, "sharps", 0) or 0)
    return 0


def _transposition_semitones(part: Any) -> int:
    try:
        instrument = part.getInstrument()
    except Exception:
        instrument = None
    transposition = getattr(instrument, "transposition", None) if instrument is not None else None
    if transposition is None:
        return 0
    for attribute in ("semitones", "chromatic"):
        value = getattr(transposition, attribute, None)
        if value is not None:
            return int(value)
    return 0


def _pitch_sequences(score: Any) -> list[tuple[list[int], list[int]]]:
    sequences: list[tuple[list[int], list[int]]] = []
    for part in score.parts:
        pcs: list[int] = []
        midis: list[int] = []
        for element in part.flatten().notes:
            for pitch_obj in element.pitches:
                pcs.append(int(pitch_obj.pitchClass))
                midis.append(int(pitch_obj.midi))
        sequences.append((pcs, midis))
    return sequences


def find_leading_line(score: Any, sample: int = SAMPLE_NOTES, threshold: float = COINCIDENCE_THRESHOLD) -> dict[str, Any] | None:
    """Leading line: part that coincides with most other parts in the first 80 notes."""
    if not score.parts:
        return None
    sequences = _pitch_sequences(score)
    names = [part_name(score, index) for index in range(len(score.parts))]
    if not sequences:
        return None

    best: dict[str, Any] | None = None
    for index, (pcs, midis) in enumerate(sequences):
        support: list[str] = []
        ratios: dict[str, float] = {}
        for other_index, (other_pcs, _) in enumerate(sequences):
            if other_index == index:
                continue
            length = min(len(pcs), len(other_pcs), sample)
            if length < 4:
                continue
            ratio = sum(a == b for a, b in zip(pcs[:length], other_pcs[:length])) / length
            ratios[names[other_index]] = round(ratio, 3)
            if ratio >= threshold:
                support.append(names[other_index])
        mean_midi = sum(midis[:sample]) / len(midis[:sample]) if midis else 0.0
        candidate = {
            "part_index": index,
            "part_name": names[index],
            "support": support,
            "coincidence": ratios,
            "mean_midi": round(mean_midi, 1),
        }
        if best is None:
            best = candidate
        else:
            # more support wins; tie → higher average pitch; tie → lower index
            if (len(candidate["support"]), candidate["mean_midi"]) > (
                len(best["support"]),
                best["mean_midi"],
            ):
                best = candidate
    if best is None:
        return None
    best["rule"] = (
        f"Parte que coincide (≥{int(threshold * 100)}%) com mais partes nos primeiros "
        f"{sample} sons; empate → parte mais aguda"
    )
    return best


def first_time_unit(score: Any) -> dict[str, Any]:
    signature = None
    for ts in score.recurse().getElementsByClass(meter.TimeSignature):
        signature = ts
        break
    if signature is None:
        return {"numerator": 4, "denominator": 4, "beat_quarter": 1.0, "compound": False, "label": "4/4"}
    numerator, denominator = int(signature.numerator), int(signature.denominator)
    compound = denominator == 8 and numerator % 3 == 0
    beat_quarter = 1.5 if compound else 4.0 / denominator
    return {
        "numerator": numerator,
        "denominator": denominator,
        "beat_quarter": beat_quarter,
        "compound": compound,
        "label": f"{numerator}/{denominator}",
    }


def run_preflight(score: Any, path: Path, filename: str) -> dict[str, Any]:
    provenance = read_provenance(path, filename)
    parts: list[dict[str, Any]] = []
    for index, part in enumerate(score.parts):
        parts.append(
            {
                "index": index,
                "name": part_name(score, index),
                "fifths": _first_fifths(part),
                "transposition": _transposition_semitones(part),
            }
        )

    distinct = sorted({p["fifths"] for p in parts})
    pitch_state = "written" if len(distinct) > 1 else "concert"
    transposing = [p for p in parts if p["transposition"] != 0]
    time_unit = first_time_unit(score)
    leading = find_leading_line(score)

    warnings: list[str] = []
    if pitch_state == "written":
        warnings.append(
            "As partes não partilham a mesma armação: a partitura parece estar em altura escrita "
            "(partes transpositoras). A proposta usa as alturas tal como estão escritas — confirme "
            "ou converta para altura de concerto antes de citar números."
        )
    if transposing:
        names = ", ".join(f"{p['name']} ({p['transposition']:+d} st)" for p in transposing)
        warnings.append(f"Partes transpositoras: {names}.")
    if provenance["omr_suspect"]:
        warnings.append(
            "O ficheiro indica software de reconhecimento óptico (OMR) ou nome de exportação: "
            "verifique a proveniência; fontes saídas de OMR ficam fora do corpus medido."
        )
    if pitch_state == "concert" and transposing:
        warnings.append(
            "As armações coincidem (altura de concerto), mas há instrumentos transpositores no ficheiro: "
            "confirme que o ficheiro não é uma exportação em altura escrita parcial."
        )

    from .harmony import role_for

    return {
        "pitch_state": pitch_state,
        "key_signatures": distinct,
        "parts": parts,
        "default_roles": [
            {"index": p["index"], "name": p["name"], "role": role_for(p["name"])} for p in parts
        ],
        "leading_line": leading,
        "time_unit": time_unit,
        "provenance": provenance,
        "filename": filename,
        "warnings": warnings,
    }


__all__ = [
    "COINCIDENCE_THRESHOLD",
    "SAMPLE_NOTES",
    "find_leading_line",
    "first_time_unit",
    "read_provenance",
    "run_preflight",
]
