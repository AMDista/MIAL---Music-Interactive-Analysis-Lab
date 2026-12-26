"""General score report: overview, melodic and rhythmic analysis, harmonic reduction."""

from __future__ import annotations

import copy
from collections import Counter
from typing import Any

from music21 import interval, note, roman

from ..score import measure_list, part_name, score_summary, unique_part_names


def _melodic_analysis(score: Any, names: dict[int, str], analyze_intervals: bool, analyze_direction: bool) -> dict[str, Any]:
    result: dict[str, Any] = {names[i]: {} for i in range(len(score.parts))}
    if not (analyze_intervals or analyze_direction):
        return result
    for index, part in enumerate(score.parts):
        notes_list = [n for n in part.recurse().notes if isinstance(n, note.Note)]
        interval_counter: Counter[str] = Counter()
        ascending = descending = 0
        for i in range(1, len(notes_list)):
            intv = interval.Interval(notes_list[i - 1], notes_list[i])
            if analyze_intervals:
                interval_counter[intv.directedName] += 1
            if analyze_direction:
                if intv.semitones > 0:
                    ascending += 1
                elif intv.semitones < 0:
                    descending += 1
        total_moves = ascending + descending
        mean_direction = (ascending - descending) / total_moves if total_moves > 0 else 0
        result[names[index]]["intervals"] = dict(interval_counter.most_common())
        result[names[index]]["ascending"] = ascending
        result[names[index]]["descending"] = descending
        result[names[index]]["mean_direction"] = round(mean_direction, 2)
    return result


def _rhythm_analysis(score: Any, names: dict[int, str], melodic: dict[str, Any]) -> None:
    for index, part in enumerate(score.parts):
        notes_list = [n for n in part.recurse().notes if isinstance(n, note.Note)]
        rhythmic_values: Counter[str] = Counter()
        for n in notes_list:
            duration = n.quarterLength
            if duration >= 4.0:
                value_name = "Whole Note"
            elif duration >= 2.0:
                value_name = "Half Note"
            elif duration >= 1.0:
                value_name = "Quarter Note"
            elif duration >= 0.5:
                value_name = "Eighth Note"
            elif duration >= 0.25:
                value_name = "Sixteenth Note"
            else:
                value_name = "Smaller value"
            rhythmic_values[value_name] += 1
        total_measures = len(measure_list(part))
        density = len(notes_list) / total_measures if total_measures > 0 else 0
        melodic.setdefault(names[index], {})["rhythm"] = {
            "values": dict(rhythmic_values.most_common()),
            "density": round(density, 2),
        }


def _roman_figure(chord_obj: Any, reduction_key: Any) -> str:
    try:
        return roman.romanNumeralFromChord(chord_obj, reduction_key).figure
    except Exception:
        return "Unknown"


def analyze_score(
    score: Any,
    harmonic_parts: list[Any] | None = None,
    analyze_intervals: bool = False,
    analyze_direction: bool = False,
    analyze_rhythm: bool = False,
    title: str | None = None,
) -> dict[str, Any]:
    """General analysis report (the /analyze payload)."""
    harmonic_parts = harmonic_parts or []
    names = unique_part_names(score)
    summary = score_summary(score, title or "Untitled")

    notes_per_instrument = {
        names[i]: len(part.recurse().notes) for i, part in enumerate(score.parts)
    }

    melodic = _melodic_analysis(score, names, bool(analyze_intervals), bool(analyze_direction))
    if analyze_rhythm:
        _rhythm_analysis(score, names, melodic)

    part_indices: list[int] = []
    for raw in harmonic_parts:
        try:
            index = int(raw)
        except (TypeError, ValueError):
            continue
        if 0 <= index < len(score.parts) and index not in part_indices:
            part_indices.append(index)

    reduction_key = None
    chord_report: list[list[Any]] = []
    if part_indices:
        reduction = score.cloneEmpty()
        for index in part_indices:
            reduction.insert(0, copy.deepcopy(score.parts[index]))
        try:
            reduction_key = reduction.analyze("key")
        except Exception:
            reduction_key = None
        if reduction.parts:
            for measure in measure_list(reduction.parts[0]):
                try:
                    chords = measure.chordify()
                except Exception:
                    chord_report.append([])
                    continue
                measure_info = []
                last_chord = None
                for element in chords.flatten().getElementsByClass("Chord"):
                    if element.isRest:
                        continue
                    if last_chord is None or element.forteClass != last_chord.forteClass:
                        measure_info.append(element)
                        last_chord = element
                chord_report.append(measure_info)

    if reduction_key is not None:
        reduction_key_label = f"{reduction_key.tonic.name} {reduction_key.mode}"
    elif part_indices:
        reduction_key_label = summary["overall_key"]
    else:
        reduction_key_label = "N/A"

    harmonic = {
        "selected_instruments": [names[i] for i in part_indices],
        "reduction_key": reduction_key_label,
        "chord_report": [],
    }

    for index, chords in enumerate(chord_report):
        measure_data: dict[str, Any] = {
            "measure": index + 1,
            "chords": [],
            "tonal_functions": [],
        }
        if not chords:
            measure_data["chords"].append("No chords")
            measure_data["tonal_functions"].append("No tonal functions")
        else:
            for chord_obj in chords:
                try:
                    measure_data["chords"].append(chord_obj.pitchedCommonName)
                except Exception:
                    measure_data["chords"].append("Unknown chord")
                if reduction_key is not None:
                    measure_data["tonal_functions"].append(_roman_figure(chord_obj, reduction_key))
                else:
                    measure_data["tonal_functions"].append("Unknown")
        harmonic["chord_report"].append(measure_data)

    return {
        "title": summary["title"],
        "general_info": {
            "total_instruments": summary["total_instruments"],
            "instrument_names": summary["instrument_names"],
            "overall_key": summary["overall_key"],
            "total_measures": summary["total_measures"],
            "time_signatures": summary["time_signatures"],
            "first_time_signature": summary["first_time_signature"],
            "measure_duration_beats": summary["measure_duration_beats"],
            "notes_per_instrument": notes_per_instrument,
        },
        "melodic_analysis": melodic,
        "harmonic_analysis": harmonic,
    }
