"""Symmetry analysis: occurrence search for R / I / RI transformations of a motif.

The previous implementation compared the pitch sequence with its own transformation
position by position, which measured how many notes equal their own mirror and gave
0% for a perfect retrograde (e.g. [C, D, E, F] -> [F, E, D, C]). This module searches
the transformed motif in the part instead:

* tonal mode: inversion is taken around the tonic of the key (2*tonic - pc mod 12);
* serial mode: the opening 12 pitch classes are treated as a tone row and all 48
  row forms (P, R, I, RI with their 12 transpositions) are searched.

Scores are the percentage of notes belonging to at least one occurrence of the
transformation (coverage), and each occurrence is reported with its measure range.
"""

from __future__ import annotations

from typing import Any

from music21 import note, pitch

DEFAULT_MOTIF_LENGTH = 6
MIN_NOTES = 4
ROW_LENGTH = 12


def _extract_notes(part: Any) -> list[dict[str, Any]]:
    notes: list[dict[str, Any]] = []
    for element in part.recurse().notes:
        if isinstance(element, note.Note):
            number = getattr(element, "measureNumber", None)
            try:
                measure = int(number) if number is not None else None
            except (TypeError, ValueError):
                measure = None
            notes.append(
                {
                    "pitch_class": int(element.pitch.pitchClass),
                    "midi": int(element.pitch.midi),
                    "name": element.pitch.nameWithOctave,
                    "measure": measure,
                }
            )
    return notes


def _pc_names(pitch_classes: list[int]) -> list[str]:
    return [pitch.Pitch(midi=60 + pc).name for pc in pitch_classes]


def _find_occurrences(sequence: list[int], pattern: list[int]) -> list[tuple[int, int]]:
    """Non-overlapping leftmost occurrences of pattern in sequence as [start, end)."""
    length = len(pattern)
    if length == 0 or len(sequence) < length:
        return []
    occurrences: list[tuple[int, int]] = []
    position = 0
    while position + length <= len(sequence):
        if sequence[position : position + length] == pattern:
            occurrences.append((position, position + length))
            position += length
        else:
            position += 1
    return occurrences


def _cover(sequence_length: int, occurrences: list[tuple[int, int]]) -> set[int]:
    covered: set[int] = set()
    for start, end in occurrences:
        covered.update(range(start, end))
    return covered


def _coverage(sequence_length: int, occurrences: list[tuple[int, int]]) -> float:
    if sequence_length == 0:
        return 0.0
    return round(100.0 * len(_cover(sequence_length, occurrences)) / sequence_length, 2)


def _measures_for(notes: list[dict[str, Any]], occurrences: list[tuple[int, int]]) -> list[int]:
    measures: set[int] = set()
    for start, end in occurrences:
        for item in notes[start:end]:
            if item["measure"] is not None:
                measures.add(int(item["measure"]))
    return sorted(measures)


def _occurrence_items(
    notes: list[dict[str, Any]], occurrences: list[tuple[int, int]]
) -> list[dict[str, Any]]:
    return [
        {
            "start_note": start,
            "end_note": end - 1,
            "start_measure": notes[start]["measure"],
            "end_measure": notes[end - 1]["measure"],
        }
        for start, end in occurrences
    ]


def _empty_symmetry(method: str, *, tonality: str | None = None,
                    tonic_pitch_class: int | None = None, mode: str | None = None) -> dict[str, Any]:
    return {
        "retrograde_score": 0.0,
        "inversion_score": 0.0,
        "retrograde_inversion_score": 0.0,
        "retrograde_measures": [],
        "inversion_measures": [],
        "ri_measures": [],
        "method": method,
        "tonality": tonality,
        "tonic_pitch_class": tonic_pitch_class,
        "mode": mode,
    }


def _validate_part(score: Any, part_index: int) -> tuple[Any, str] | tuple[None, str]:
    if not score.parts:
        return None, "No parts found"
    if not isinstance(part_index, int) or part_index < 0 or part_index >= len(score.parts):
        return None, f"Part index {part_index} out of range"
    part = score.parts[part_index]
    return part, part.partName or f"Part {part_index + 1}"


def analyze_symmetry_tonal(
    score: Any, part_index: int = 0, motif_length: int | None = None
) -> dict[str, Any]:
    """Tonal symmetry: R, I (mirror around the tonic) and RI applied to the opening motif."""
    try:
        key_sig = score.analyze("key")
    except Exception:
        key_sig = None
    tonic_pc = int(key_sig.tonic.pitchClass) if key_sig else 0
    tonality = str(key_sig.tonic) if key_sig else "C"
    mode = str(key_sig.mode) if key_sig else "unknown"

    part, part_label = _validate_part(score, part_index)
    if part is None:
        return {
            "error": part_label,
            "symmetry": _empty_symmetry("tonal", tonality=tonality, tonic_pitch_class=tonic_pc, mode=mode),
        }
    part_name = part_label

    notes = _extract_notes(part)
    if len(notes) < MIN_NOTES:
        return {
            "part_name": part_name,
            "symmetry": _empty_symmetry("tonal", tonality=tonality, tonic_pitch_class=tonic_pc, mode=mode),
            "summary": f"{part_name}: Too short for symmetry analysis (needs at least {MIN_NOTES} notes)",
        }

    sequence = [item["pitch_class"] for item in notes]
    requested = DEFAULT_MOTIF_LENGTH if motif_length is None else int(motif_length)
    motif_len = max(MIN_NOTES, min(requested, len(sequence)))
    motif = sequence[:motif_len]

    patterns = {
        "R": list(reversed(motif)),
        "I": [(2 * tonic_pc - pc) % 12 for pc in motif],
        "RI": [(2 * tonic_pc - pc) % 12 for pc in reversed(motif)],
    }

    occurrences = {family: _find_occurrences(sequence, pattern) for family, pattern in patterns.items()}
    scores = {family: _coverage(len(sequence), occ) for family, occ in occurrences.items()}
    measures = {family: _measures_for(notes, occ) for family, occ in occurrences.items()}

    symmetry: dict[str, Any] = {
        "retrograde_score": scores["R"],
        "inversion_score": scores["I"],
        "retrograde_inversion_score": scores["RI"],
        "retrograde_measures": measures["R"],
        "inversion_measures": measures["I"],
        "ri_measures": measures["RI"],
        "method": "tonal",
        "tonality": tonality,
        "tonic_pitch_class": tonic_pc,
        "mode": mode,
        "notes_analyzed": len(sequence),
        "motif": {
            "length": motif_len,
            "pitch_classes": motif,
            "note_names": [item["name"] for item in notes[:motif_len]],
            "start_measure": notes[0]["measure"],
            "transforms": {
                family: {"pitch_classes": pattern, "note_names": _pc_names(pattern)}
                for family, pattern in patterns.items()
            },
        },
        "occurrences": {
            family: {
                "count": len(occ),
                "covered_notes": len(_cover(len(sequence), occ)),
                "items": _occurrence_items(notes, occ),
            }
            for family, occ in occurrences.items()
        },
        "interpretation": (
            "Percentagem de notas da parte que pertencem a ocorrências do motivo "
            "transformado (R, I em torno da tónica, RI)."
        ),
    }
    return {
        "part_name": part_name,
        "symmetry": symmetry,
        "summary": (
            f"Análise Tonal em {tonality} {mode.capitalize()}: "
            f"R={scores['R']:.1f}%, I={scores['I']:.1f}%, RI={scores['RI']:.1f}% "
            f"(motivo de {motif_len} notas)"
        ),
    }


def analyze_symmetry_serial(
    score: Any, part_index: int = 0, motif_length: int | None = None
) -> dict[str, Any]:
    """Serial symmetry: search all P/R/I/RI row forms of the opening 12 pitch classes."""
    part, part_label = _validate_part(score, part_index)
    if part is None:
        return {"error": part_label, "symmetry": _empty_symmetry("serial")}
    part_name = part_label

    notes = _extract_notes(part)
    if len(notes) < ROW_LENGTH:
        return {
            "part_name": part_name,
            "symmetry": _empty_symmetry("serial"),
            "summary": f"{part_name}: Too short for serial analysis (needs at least {ROW_LENGTH} notes)",
        }

    sequence = [item["pitch_class"] for item in notes]
    row = sequence[:ROW_LENGTH]
    row_valid = len(set(row)) == ROW_LENGTH

    inversion_base = [(-pc) % 12 for pc in row]
    retrograde_base = list(reversed(row))
    retrograde_inversion_base = list(reversed(inversion_base))

    forms: list[dict[str, Any]] = []
    for family, base in (
        ("P", row),
        ("R", retrograde_base),
        ("I", inversion_base),
        ("RI", retrograde_inversion_base),
    ):
        for transposition in range(12):
            pattern = [(pc + transposition) % 12 for pc in base]
            for start, end in _find_occurrences(sequence, pattern):
                forms.append(
                    {
                        "form": f"{family}{transposition}",
                        "family": family,
                        "transposition": transposition,
                        "start_note": start,
                        "end_note": end - 1,
                        "start_measure": notes[start]["measure"],
                        "end_measure": notes[end - 1]["measure"],
                    }
                )

    def family_occurrences(family: str) -> list[tuple[int, int]]:
        pairs = [
            (item["start_note"], item["end_note"] + 1)
            for item in forms
            if item["family"] == family
        ]
        return sorted(set(pairs))

    occurrences = {family: family_occurrences(family) for family in ("P", "R", "I", "RI")}
    scores = {family: _coverage(len(sequence), occ) for family, occ in occurrences.items()}
    measures = {family: _measures_for(notes, occ) for family, occ in occurrences.items()}

    symmetry: dict[str, Any] = {
        "retrograde_score": scores["R"],
        "inversion_score": scores["I"],
        "retrograde_inversion_score": scores["RI"],
        "retrograde_measures": measures["R"],
        "inversion_measures": measures["I"],
        "ri_measures": measures["RI"],
        "prime_score": scores["P"],
        "prime_measures": measures["P"],
        "method": "serial",
        "tonality": None,
        "tonic_pitch_class": None,
        "mode": "serial",
        "notes_analyzed": len(sequence),
        "row": {
            "pitch_classes": row,
            "note_names": [item["name"] for item in notes[:ROW_LENGTH]],
            "valid": row_valid,
        },
        "forms_found": forms,
        "occurrences": {
            family: {
                "count": len(occ),
                "covered_notes": len(_cover(len(sequence), occ)),
                "items": _occurrence_items(notes, occ),
            }
            for family, occ in occurrences.items()
        },
        "interpretation": (
            "Percentagem de notas da parte abrangidas por ocorrências de formas da série "
            "(P, R, I, RI e respectivas transposições)."
        ),
    }
    return {
        "part_name": part_name,
        "symmetry": symmetry,
        "summary": (
            f"Análise Serial (12-tone): P={scores['P']:.1f}%, R={scores['R']:.1f}%, "
            f"I={scores['I']:.1f}%, RI={scores['RI']:.1f}%"
        ),
    }


def analyze_symmetry(
    score: Any, part_index: int = 0, environment: str = "tonal", motif_length: int | None = None
) -> dict[str, Any]:
    if environment == "serial":
        return analyze_symmetry_serial(score, part_index=part_index)
    return analyze_symmetry_tonal(score, part_index=part_index, motif_length=motif_length)
