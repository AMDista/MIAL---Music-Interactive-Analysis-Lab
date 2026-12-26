"""Leitura harmónica «music21 sob script»: proposta ponderada por tempo.

Porte fiel de ``acordes_tempo.py`` da skill ``musicxml-score-analysis`` (parâmetros do
Quadro L.1 do Anexo N da tese):

- pesos por tempo: duração da classe de altura × papel da parte (melodia 0,5, interior 1,0,
  baixo 1,3) × ataque no tempo (1,3) × nota curta fora do tempo (0,35);
- 96 hipóteses por tempo (8 modelos × 12 fundamentais), penalização de modelo,
  notas estranhas (−1,2), notas em falta (−0,5/n), bónus do baixo e continuidade;
- redução ao compasso: 1.º tempo sempre cifrado; nos restantes só há mudança quando o
  acorde anterior fica mais de 0,12 abaixo do novo, o novo alcança 0,25 e soa alguma
  parte além da melodia.

Cada tempo guarda também a leitura ingénua do music21 (``music21 sem ajustes``), para
que os dois estados possam ser comparados lado a lado.
"""

from __future__ import annotations

from typing import Any

from music21 import chord as m21chord
from music21 import harmony as m21harmony
from music21 import key as m21key
from music21 import pitch as m21pitch
from music21 import note

from ..score import measure_list, part_name

# -- parâmetros do script (Quadro L.1) ---------------------------------------

TEMPLATES: dict[str, tuple[tuple[int, ...], float]] = {
    "": ([0, 4, 7], 0.0),
    "m": ([0, 3, 7], 0.0),
    "7": ([0, 4, 7, 10], 0.15),
    "dim": ([0, 3, 6], 0.10),
    "dim7": ([0, 3, 6, 9], 0.15),
    "m7b5": ([0, 3, 6, 10], 0.20),
    "m7": ([0, 3, 7, 10], 0.20),
    "aug": ([0, 4, 8], 0.30),
}

MELODY_NAMES = ("flauta", "violino 1", "violinos 1", "trompete")
BASS_NAMES = (
    "contrabaixo",
    "violoncelo",
    "clarinete baixo",
    "baixo el",
    "saxofone tenor",
    "trombone",
    "rabecão",
)

ROLE_WEIGHTS = {"mel": 0.5, "inner": 1.0, "bass": 1.3}
OFFBEAT_SHORT_FACTOR = 0.35
ATTACK_FACTOR = 1.3
FOREIGN_PENALTY = 1.2
MISSING_NOTE_THRESHOLD = 0.05
CHANGE_MARGIN = 0.12
CHANGE_MIN_SCORE = 0.25

FLAT_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
SHARP_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
MINOR_SCALE = [0, 2, 3, 5, 7, 8, 10]
SIXTH_INTERVALS = {"6": (0, 4, 7, 9), "m6": (0, 3, 7, 9)}
NUMERALS = ["I", "II", "III", "IV", "V", "VI", "VII"]
FUNCTIONS = ["T", "S", "T", "S", "D", "T", "D"]  # I ii iii IV V vi vii
CHROMATIC_DEGREES = {
    "major": {1: ("♭", 2), 3: ("♭", 3), 6: ("♯", 4), 8: ("♭", 6), 10: ("♭", 7)},
    "minor": {1: ("♭", 2), 4: ("♯", 3), 6: ("♯", 4), 9: ("♯", 6), 11: ("♯", 7)},
}


class HarmonyError(ValueError):
    """Erro de leitura harmónica (partitura sem partes, parâmetros inválidos…)."""


def role_for(name: str) -> str:
    lowered = (name or "").lower()
    if any(lowered.startswith(prefix) for prefix in MELODY_NAMES):
        return "mel"
    if any(lowered.startswith(prefix) for prefix in BASS_NAMES):
        return "bass"
    return "inner"


def note_name(pc: int, fifths: int) -> str:
    pc %= 12
    return (SHARP_NAMES if fifths > 0 else FLAT_NAMES)[pc]


def chord_label(root: int, kind: str, fifths: int, bass: int | None = None) -> str:
    label = note_name(root, fifths) + kind
    if bass is not None and bass % 12 != root % 12:
        label += "/" + note_name(bass, fifths)
    return label


def best_chord(weights: dict[int, float], bass_pc: int | None, previous: tuple[int, str] | None) -> list[tuple[float, int, str]]:
    total = sum(weights.values()) or 1.0
    results: list[tuple[float, int, str]] = []
    for root in range(12):
        for kind, (intervals, penalty) in TEMPLATES.items():
            tones = {(root + step) % 12 for step in intervals}
            inside = sum(value for pc, value in weights.items() if pc in tones)
            outside = sum(value for pc, value in weights.items() if pc not in tones)
            missing = 0
            for step in intervals:
                if weights.get((root + step) % 12, 0) < MISSING_NOTE_THRESHOLD * total and step != 7:
                    missing += 1
            score = inside - FOREIGN_PENALTY * outside - penalty * total - 0.5 * missing * total / len(intervals)
            if bass_pc is not None:
                if bass_pc % 12 == root:
                    score += 0.35 * total
                elif bass_pc % 12 in tones:
                    score += 0.10 * total
                else:
                    score -= 0.20 * total
            if previous and previous == (root, kind):
                score += 0.05 * total
            results.append((score / total, root, kind))
    results.sort(reverse=True)
    return results


def naive_label(pitches: list[Any]) -> str:
    if not pitches:
        return ""
    try:
        chord_obj = m21chord.Chord(pitches)
        return m21harmony.chordSymbolFromChord(chord_obj).figure
    except Exception:
        return "?"


def reduce_measure(measure: dict[str, Any], previous_chord: tuple[int, str] | None) -> tuple[list[dict[str, Any]], tuple[int, str] | None]:
    chords: list[dict[str, Any]] = []
    current = previous_chord
    for beat in measure["beats"]:
        if not beat["best"]:
            continue
        score, root, kind = beat["best"][0]
        if not beat["acc"] and current is not None:
            continue  # only the melody sounds: keep the previous harmony
        if current is not None and (root, kind) != (current[0], current[1]) and beat["beat"] > 0:
            alternative = [c for c in beat["best"] if (c[1], c[2]) == (current[0], current[1])]
            if alternative and alternative[0][0] >= score - CHANGE_MARGIN:
                continue
            if score < CHANGE_MIN_SCORE:
                continue
        if beat["beat"] == 0 or current is None or (root, kind) != (current[0], current[1]):
            chords.append(
                {
                    "off": beat["off"],
                    "root": root,
                    "kind": kind,
                    "score": score,
                    "bass": beat["bass_pc"],
                }
            )
            current = (root, kind)
    return chords, current


# -- graus e funções (L-R1 a L-R3) -------------------------------------------


def _key_context(key_obj: Any) -> tuple[int, str]:
    if key_obj is None:
        return 0, "major"
    mode = str(getattr(key_obj, "mode", "major") or "major")
    if mode not in ("major", "minor"):
        mode = "major"
    return int(key_obj.tonic.pitchClass), mode


def roman_and_function(root: int, kind: str, bass_pc: int | None, tonic_pc: int, mode: str) -> dict[str, Any]:
    """Grau, inversão e função (T/S/D) de uma cifra proposta, relativa à tonalidade."""
    scale = MINOR_SCALE if mode == "minor" else MAJOR_SCALE
    offset = (root - tonic_pc) % 12
    accidental = ""
    if offset in scale:
        degree_index = scale.index(offset)
    else:
        lookup = CHROMATIC_DEGREES["minor" if mode == "minor" else "major"]
        accidental, degree_number = lookup.get(offset, ("", 1))
        degree_index = degree_number - 1

    major_like = kind in ("", "7", "aug", "6")
    numeral = NUMERALS[degree_index] if major_like else NUMERALS[degree_index].lower()
    suffix = {
        "": "",
        "m": "",
        "7": "7",
        "m7": "7",
        "dim": "°",
        "dim7": "°7",
        "m7b5": "ø7",
        "aug": "+",
        "6": "6",
        "m6": "6",
    }.get(kind, "")

    intervals = SIXTH_INTERVALS.get(kind) or TEMPLATES[kind][0]
    inversion: int | None = None
    figure = ""
    slash = ""
    if bass_pc is not None:
        relative = (bass_pc - root) % 12
        fourth = len(intervals) > 3
        if relative == 0:
            inversion = 0
        elif relative == intervals[1]:
            inversion = 1
            figure = "6/5" if fourth else "6"
        elif len(intervals) > 2 and relative == intervals[2]:
            inversion = 2
            figure = "4/3" if fourth else "6/4"
        elif fourth and relative == intervals[3]:
            inversion = 3
            figure = "4/2"
        else:
            slash = "/" + FLAT_NAMES[bass_pc % 12]

    if figure and suffix.endswith("7"):
        suffix = suffix[:-1]

    roman = f"{accidental}{numeral}{suffix}{figure}{slash}"
    function = FUNCTIONS[degree_index]
    return {
        "roman": roman,
        "degree": degree_index + 1,
        "accidental": accidental,
        "quality": kind,
        "inversion": inversion,
        "function": function,
    }


def annotate_chords(measures: list[dict[str, Any]], key_obj: Any) -> None:
    """Add roman numeral, inversion and function to every script chord (in place)."""
    tonic_pc, mode = _key_context(key_obj)
    flat_chords: list[dict[str, Any]] = []
    for measure in measures:
        for chord_data in measure["chords"]:
            info = roman_and_function(
                chord_data["root"], chord_data["kind"], chord_data.get("bass"), tonic_pc, mode
            )
            chord_data.update(info)
            flat_chords.append(chord_data)

    # L-R3: tonic in second inversion immediately before a dominant counts as dominant.
    for current, following in zip(flat_chords, flat_chords[1:]):
        if current["degree"] == 1 and current["inversion"] == 2 and following["function"] == "D":
            current["function"] = "D"
            current["function_note"] = "6/4 cadencial"


# -- main entry point ---------------------------------------------------------


def analyse_harmony(score: Any, roles_override: dict[int, str] | None = None) -> dict[str, Any]:
    """Compute the per-beat weighted chord proposal (music21 sob script)."""
    all_parts = list(score.parts)
    if not all_parts:
        raise HarmonyError("No parts found")

    filtered = [
        (index, part)
        for index, part in enumerate(all_parts)
        if "bateria" not in (part.partName or "").lower()
    ]
    if not filtered:
        raise HarmonyError("Nenhuma parte com altura (bateria excluída)")

    roles: list[str] = []
    parts_info: list[dict[str, Any]] = []
    for original_index, part in filtered:
        override = (roles_override or {}).get(original_index)
        role = override if override in ROLE_WEIGHTS else role_for(part.partName or "")
        roles.append(role)
        parts_info.append({"index": original_index, "name": part.partName or f"Part {original_index + 1}", "role": role})

    measures_by_part = [measure_list(part) for _, part in filtered]
    if not any(measures_by_part) or not measures_by_part[0]:
        raise HarmonyError("Partitura sem compassos")
    total_measures = min(len(m) for m in measures_by_part)

    try:
        key_obj = score.analyze("key")
    except Exception:
        key_obj = None
    key_label = f"{key_obj.tonic.name} {key_obj.mode}" if key_obj is not None else "Unknown"

    time_signature = None
    fifths = 0
    beat_previous: tuple[int, str] | None = None
    reduction_previous: tuple[int, str] | None = None
    measures_out: list[dict[str, Any]] = []

    for measure_index in range(total_measures):
        reference = measures_by_part[0][measure_index]
        if reference.timeSignature is not None:
            time_signature = reference.timeSignature
        key_signature = getattr(reference, "keySignature", None)
        if key_signature is not None:
            fifths = int(getattr(key_signature, "sharps", 0) or 0)
        numerator = time_signature.numerator if time_signature is not None else 4
        denominator = time_signature.denominator if time_signature is not None else 4

        measure_length = float(reference.barDuration.quarterLength)
        highest = max(float(m[measure_index].highestTime) for m in measures_by_part if measure_index < len(m))
        beat_length = 1.5 if (denominator == 8 and numerator % 3 == 0) else 4.0 / denominator
        beat_count = max(1, round(min(highest, measure_length) / beat_length)) if highest > 0 else 1

        notes: list[tuple[float, float, int, int, str, int, str]] = []
        for part_index, measures in enumerate(measures_by_part):
            if measure_index >= len(measures):
                continue
            measure = measures[measure_index]
            for element in measure.recurse().notes:
                offset = float(element.getOffsetInHierarchy(measure))
                duration = float(element.quarterLength)
                if duration == 0:
                    continue
                for pitch_obj in element.pitches:
                    notes.append(
                        (
                            offset,
                            offset + duration,
                            int(pitch_obj.pitchClass),
                            int(pitch_obj.midi),
                            roles[part_index],
                            part_index,
                            pitch_obj.nameWithOctave.replace("-", "b"),
                        )
                    )

        beats: list[dict[str, Any]] = []
        for beat_index in range(beat_count):
            start, end = beat_index * beat_length, (beat_index + 1) * beat_length
            weights: dict[int, float] = {}
            sounding: list[Any] = []
            accompaniment = False
            melody_parts: list[tuple[int, str]] = []
            acc_parts: list[tuple[int, str]] = []
            for note_start, note_end, pc, midi, role, _part_index, note_name in notes:
                overlap = min(note_end, end) - max(note_start, start)
                if overlap <= 0:
                    continue
                factor = ROLE_WEIGHTS[role]
                if note_start > start + 1e-6 and (note_end - note_start) < beat_length / 2 + 1e-6:
                    factor *= OFFBEAT_SHORT_FACTOR
                if note_start <= start + 1e-6:
                    factor *= ATTACK_FACTOR
                weights[pc] = weights.get(pc, 0.0) + overlap * factor
                sounding.append(m21pitch.Pitch(midi=midi))
                if role != "mel":
                    accompaniment = True
                if role == "mel":
                    if start - 1e-6 <= note_start < end - 1e-6:
                        melody_parts.append((midi, note_name))
                    elif note_start < start - 1e-6 < note_end:
                        melody_parts.append((midi, f"({note_name})"))
                else:
                    if note_start < start - 1e-6 < note_end:
                        acc_parts.append((midi, f"({note_name})"))
                    else:
                        suffix = "'" if note_start > start + 1e-6 else ""
                        acc_parts.append((midi, note_name + suffix))

            at_start = sorted(
                (midi, pc) for (s, e, pc, midi, _role, _part_index, _name) in notes if s <= start + 1e-6 < e
            )
            bass_pc = at_start[0][1] if at_start else None
            candidates = best_chord(weights, bass_pc, beat_previous) if weights else []
            naive = naive_label(sounding)
            best = [(round(score_value, 2), root, kind) for score_value, root, kind in candidates[:3]]
            beats.append(
                {
                    "beat": beat_index,
                    "off": start,
                    "w": {FLAT_NAMES[pc % 12]: round(value, 2) for pc, value in sorted(weights.items())},
                    "bass": FLAT_NAMES[bass_pc % 12] if bass_pc is not None else None,
                    "bass_pc": bass_pc,
                    "best": best,
                    "naive": naive,
                    "acc": accompaniment,
                    "melody": [name for _, name in sorted(set(melody_parts))],
                    "accompaniment": [name for _, name in sorted(set(acc_parts))],
                }
            )
            if candidates:
                beat_previous = (candidates[0][1], candidates[0][2])

        measure_entry: dict[str, Any] = {
            "idx": measure_index,
            "number": reference.number if isinstance(reference.number, int) else measure_index + 1,
            "ts": f"{numerator}/{denominator}",
            "fifths": fifths,
            "beatlen": beat_length,
            "beats": beats,
            "chords": [],
        }
        chords, reduction_previous = reduce_measure(measure_entry, reduction_previous)
        for chord_data in chords:
            chord_data["label"] = chord_label(chord_data["root"], chord_data["kind"], fifths, chord_data.get("bass"))
        measure_entry["chords"] = chords
        measure_entry["naive"] = " ".join(beat["naive"] for beat in beats)
        measures_out.append(measure_entry)

    annotate_chords(measures_out, key_obj)

    # Cifra em vigor em cada tempo (para a tabela da interface)
    for measure_entry in measures_out:
        chords = measure_entry["chords"]
        for beat in measure_entry["beats"]:
            in_force = None
            for chord_data in chords:
                if chord_data["off"] <= beat["off"] + 1e-6:
                    in_force = chord_data
            if in_force is None and chords:
                in_force = chords[0]
            beat["script_label"] = in_force["label"] if in_force else None
            beat["script_roman"] = in_force.get("roman") if in_force else None
            beat["script_function"] = in_force.get("function") if in_force else None
            beat["candidates"] = [
                {"score": score_value, "root": root, "kind": kind, "label": chord_label(root, kind, fifths)}
                for score_value, root, kind in beat["best"]
            ]

    return {
        "method": "script",
        "key": key_label,
        "key_tonic": key_obj.tonic.name if key_obj is not None else None,
        "key_mode": key_obj.mode if key_obj is not None else None,
        "roles": parts_info,
        "measures": measures_out,
        "summary": (
            f"music21 sob script — {key_label}: {len(measures_out)} compassos, "
            f"{sum(len(m['chords']) for m in measures_out)} cifras propostas"
        ),
        "parameters": {
            "role_weights": ROLE_WEIGHTS,
            "attack_factor": ATTACK_FACTOR,
            "offbeat_short_factor": OFFBEAT_SHORT_FACTOR,
            "foreign_penalty": FOREIGN_PENALTY,
            "change_margin": CHANGE_MARGIN,
            "change_min_score": CHANGE_MIN_SCORE,
            "templates": {kind: {"intervals": ivs, "penalty": pen} for kind, (ivs, pen) in TEMPLATES.items()},
        },
    }


def flat_script_chords(proposal: dict[str, Any]) -> list[dict[str, Any]]:
    """All script chords in reading order, with measure info attached."""
    rows: list[dict[str, Any]] = []
    for measure in proposal.get("measures", []):
        for chord_data in measure.get("chords", []):
            rows.append(
                {
                    "measure_index": measure["idx"],
                    "measure_number": measure["number"],
                    "ts": measure["ts"],
                    **chord_data,
                }
            )
    return rows


__all__ = [
    "HarmonyError",
    "analyse_harmony",
    "annotate_chords",
    "best_chord",
    "chord_label",
    "flat_script_chords",
    "naive_label",
    "reduce_measure",
    "role_for",
    "roman_and_function",
]
