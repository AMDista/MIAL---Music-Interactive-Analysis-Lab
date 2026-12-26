"""Advanced analyses (cadences, modulation, texture, chromaticism, statistics…)."""

from __future__ import annotations

import copy
from typing import Any, Callable

from music21 import interval, note, stream

from ..score import measure_list, measure_number, part_name


def _overall_key(score: Any) -> Any:
    try:
        return score.analyze("key")
    except Exception:
        return None


def _key_label(key_obj: Any) -> str:
    return f"{key_obj.tonic.name} {key_obj.mode}" if key_obj is not None else "Unknown"


def _measure_bass_pc(measure: Any) -> int | None:
    try:
        chordified = measure.chordify()
    except Exception:
        return None
    notes = list(chordified.recurse().notes)
    if not notes:
        return None
    lowest = min(notes, key=lambda element: element.pitch.midi if hasattr(element, "pitch") else (
        min(p.midi for p in element.pitches) if hasattr(element, "pitches") else 0
    ))
    try:
        return int(lowest.pitch.pitchClass)
    except Exception:
        try:
            return int(min(p.pitchClass for p in lowest.pitches))
        except Exception:
            return None


def analyze_cadences(score: Any) -> dict[str, Any]:
    """Detect V–I (authentic) and IV–I (plagal) bass motions in the closing measures."""
    try:
        key_obj = _overall_key(score)
        tonic = int(key_obj.tonic.pitchClass) if key_obj is not None else 0
        dominant = (tonic + 7) % 12
        subdominant = (tonic + 5) % 12

        cadences: list[dict[str, Any]] = []
        for part_idx, part in enumerate(score.parts):
            measures = measure_list(part)
            label = part_name(score, part_idx)
            for i in range(max(1, len(measures) - 8), len(measures)):
                prev_bass = _measure_bass_pc(measures[i - 1])
                current_bass = _measure_bass_pc(measures[i])
                if prev_bass is None or current_bass is None:
                    continue
                number = measure_number(measures[i], i)
                if prev_bass == dominant and current_bass == tonic:
                    cadences.append({
                        "measure": number,
                        "type": "Authentic (V-I)",
                        "strength": 0.95,
                        "instrument": label,
                    })
                elif prev_bass == subdominant and current_bass == tonic:
                    cadences.append({
                        "measure": number,
                        "type": "Plagal (IV-I)",
                        "strength": 0.80,
                        "instrument": label,
                    })
        return {
            "cadences": cadences,
            "total_cadences": len(cadences),
            "summary": f"Found {len(cadences)} cadences in score",
        }
    except Exception as exc:
        return {"error": f"Cadence detection failed: {exc}", "cadences": []}


def analyze_modulation(score: Any, window_size: int = 4) -> dict[str, Any]:
    """Estimate local keys in windows of measures and report key changes."""
    try:
        if not score.parts:
            return {"error": "No parts found", "modulations": []}
        first_part = score.parts[0]
        measures = measure_list(first_part)
        local_keys: list[dict[str, Any]] = []

        for start in range(0, max(0, len(measures) - window_size + 1), window_size):
            section = stream.Score()
            chunk = stream.Part()
            for measure in measures[start : start + window_size]:
                chunk.append(copy.deepcopy(measure))
            section.append(chunk)
            try:
                key_obj = section.analyze("key")
            except Exception:
                continue
            local_keys.append({
                "measure": measure_number(measures[start], start),
                "key": _key_label(key_obj),
                "confidence": 0.7,
            })

        modulations: list[dict[str, Any]] = []
        for previous, current in zip(local_keys, local_keys[1:]):
            if current["key"] != previous["key"]:
                modulations.append({
                    "from_measure": previous["measure"],
                    "to_measure": current["measure"],
                    "from_key": previous["key"],
                    "to_key": current["key"],
                })
        return {
            "local_keys": local_keys,
            "modulations": modulations,
            "total_modulations": len(modulations),
            "summary": f"Found {len(modulations)} key modulations",
        }
    except Exception as exc:
        return {"error": f"Modulation analysis failed: {exc}", "modulations": []}


def analyze_voice_leading(score: Any) -> dict[str, Any]:
    try:
        voice_leading_data: list[dict[str, Any]] = []
        for part_idx, part in enumerate(score.parts):
            notes_list = [n for n in part.recurse().notes if isinstance(n, note.Note)]
            if len(notes_list) < 2:
                continue
            leaps = 0
            stepwise = 0
            leap_intervals: list[int] = []
            for i in range(1, len(notes_list)):
                semitones = abs(interval.Interval(notes_list[i - 1], notes_list[i]).semitones)
                if semitones > 2:
                    leaps += 1
                    leap_intervals.append(semitones)
                else:
                    stepwise += 1
            pitches = [n.pitch.midi for n in notes_list]
            voice_leading_data.append({
                "instrument": part_name(score, part_idx),
                "total_notes": len(notes_list),
                "leaps": leaps,
                "average_leap": round(sum(leap_intervals) / len(leap_intervals), 2) if leap_intervals else 0,
                "stepwise_motion": stepwise,
                "pitch_range": f"{min(pitches)} - {max(pitches)} MIDI",
            })
        return {
            "voice_analysis": voice_leading_data,
            "summary": f"Analyzed {len(voice_leading_data)} voices",
        }
    except Exception as exc:
        return {"error": f"Voice leading analysis failed: {exc}", "voice_analysis": []}


def analyze_dissonance(score: Any) -> dict[str, Any]:
    """Melodic-interval dissonance (between consecutive notes of each part)."""
    try:
        dissonance_data: dict[str, Any] = {
            "dissonant_intervals": [],
            "consonant_intervals": [],
            "dissonance_moments": [],
            "dissonance_percentage": 0,
        }
        dissonant_semitones = {1, 2, 6, 10, 11}
        total_intervals = 0
        dissonant_count = 0
        for part_idx, part in enumerate(score.parts):
            notes_list = [n for n in part.recurse().notes if isinstance(n, note.Note)]
            for i in range(1, len(notes_list)):
                intv = interval.Interval(notes_list[i - 1], notes_list[i])
                total_intervals += 1
                if abs(intv.semitones) % 12 in dissonant_semitones:
                    dissonant_count += 1
                    dissonance_data["dissonant_intervals"].append({
                        "from": str(notes_list[i - 1].pitch),
                        "to": str(notes_list[i].pitch),
                        "interval": intv.name,
                        "instrument": part_name(score, part_idx),
                    })
                else:
                    dissonance_data["consonant_intervals"].append(intv.name)
        if total_intervals > 0:
            dissonance_data["dissonance_percentage"] = round(dissonant_count / total_intervals * 100, 2)
        return {
            "dissonance": dissonance_data,
            "total_intervals_analyzed": total_intervals,
            "summary": f"{dissonance_data['dissonance_percentage']}% dissonance detected",
        }
    except Exception as exc:
        return {"error": f"Dissonance analysis failed: {exc}", "dissonance": {}}


def analyze_harmonic_functions(score: Any) -> dict[str, Any]:
    try:
        harmonic_data: dict[str, Any] = {
            "triads": 0,
            "seventh_chords": 0,
            "extended_chords": 0,
            "altered_chords": 0,
            "chord_breakdown": {},
        }
        for part in score.parts:
            for measure in measure_list(part):
                try:
                    chords = measure.chordify()
                except Exception:
                    continue
                for chord_obj in chords.flatten().getElementsByClass("Chord"):
                    if chord_obj.isRest:
                        continue
                    pitch_count = len(chord_obj.pitches)
                    if pitch_count == 3:
                        harmonic_data["triads"] += 1
                    elif pitch_count == 4:
                        harmonic_data["seventh_chords"] += 1
                    else:
                        harmonic_data["extended_chords"] += 1
                    try:
                        name = chord_obj.pitchedCommonName
                        harmonic_data["chord_breakdown"][name] = harmonic_data["chord_breakdown"].get(name, 0) + 1
                    except Exception:
                        pass
        return {
            "harmonic_functions": harmonic_data,
            "summary": (
                f"Triads: {harmonic_data['triads']}, Sevenths: {harmonic_data['seventh_chords']}, "
                f"Extended: {harmonic_data['extended_chords']}"
            ),
        }
    except Exception as exc:
        return {"error": f"Harmonic functions analysis failed: {exc}", "harmonic_functions": {}}


def analyze_phrase_structure(score: Any) -> dict[str, Any]:
    """Heuristic phrase segmentation: blocks of four measures per part."""
    try:
        phrases: list[dict[str, Any]] = []
        for part_idx, part in enumerate(score.parts):
            measures = measure_list(part)
            total = len(measures)
            if total == 0:
                continue
            label = part_name(score, part_idx)
            start = 1
            for index in range(4, total, 4):
                phrases.append({
                    "instrument": label,
                    "start_measure": start,
                    "end_measure": index,
                    "length": index - start + 1,
                })
                start = index + 1
            if start <= total:
                phrases.append({
                    "instrument": label,
                    "start_measure": start,
                    "end_measure": total,
                    "length": total - start + 1,
                })
        return {
            "phrases": phrases,
            "total_phrases": len(phrases),
            "summary": f"Identified {len(phrases)} phrases",
        }
    except Exception as exc:
        return {"error": f"Phrase structure analysis failed: {exc}", "phrases": []}


def analyze_texture(score: Any) -> dict[str, Any]:
    try:
        texture_data: dict[str, Any] = {
            "sections": [],
            "average_note_density": 0,
            "harmonic_rhythm": [],
        }
        measures = measure_list(score.parts[0]) if score.parts else []
        counts: list[int] = []
        for index, measure in enumerate(measures):
            count = len(measure.flatten().notes)
            counts.append(count)
            if count < 5:
                density = "Sparse"
            elif count < 10:
                density = "Moderate"
            else:
                density = "Dense"
            texture_data["harmonic_rhythm"].append({
                "measure": measure_number(measure, index),
                "note_count": count,
                "density": density,
            })
        if counts:
            texture_data["average_note_density"] = round(sum(counts) / len(counts), 2)
        return {
            "texture": texture_data,
            "summary": f"Average density: {texture_data['average_note_density']} notes/measure",
        }
    except Exception as exc:
        return {"error": f"Texture analysis failed: {exc}", "texture": {}}


def analyze_chromatic(score: Any) -> dict[str, Any]:
    try:
        chromatic_data: dict[str, Any] = {
            "chromatic_notes": 0,
            "accidentals": {},
            "chromatic_passages": [],
            "diatonic_percentage": 0,
        }
        key_obj = _overall_key(score)
        if key_obj is not None:
            diatonic_pitches = {int(p.pitchClass) for p in key_obj.getPitches()}
        else:
            diatonic_pitches = {0, 2, 4, 5, 7, 9, 11}
        total_notes = 0
        chromatic_count = 0
        for part in score.parts:
            for n in [x for x in part.recurse().notes if isinstance(x, note.Note)]:
                total_notes += 1
                if int(n.pitch.pitchClass) not in diatonic_pitches:
                    chromatic_count += 1
                    accidental = str(n.pitch.accidental) if n.pitch.accidental else "natural"
                    chromatic_data["accidentals"][accidental] = chromatic_data["accidentals"].get(accidental, 0) + 1
        chromatic_data["chromatic_notes"] = chromatic_count
        if total_notes > 0:
            chromatic_data["diatonic_percentage"] = round((total_notes - chromatic_count) / total_notes * 100, 2)
        return {
            "chromaticism": chromatic_data,
            "summary": f"{chromatic_data['diatonic_percentage']}% diatonic notes",
        }
    except Exception as exc:
        return {"error": f"Chromatic analysis failed: {exc}", "chromaticism": {}}


def analyze_complete_statistics(score: Any) -> dict[str, Any]:
    try:
        stats: dict[str, Any] = {
            "total_notes": 0,
            "unique_pitches": 0,
            "average_duration": 0,
            "total_measures": 0,
            "parts_count": len(score.parts),
            "average_notes_per_measure": 0,
            "pitch_distribution": {},
        }
        unique_pitches: set[int] = set()
        total_duration = 0.0
        for part in score.parts:
            for n in [x for x in part.recurse().notes if isinstance(x, note.Note)]:
                stats["total_notes"] += 1
                unique_pitches.add(int(n.pitch.pitchClass))
                total_duration += float(n.quarterLength)
                name = n.pitch.name
                stats["pitch_distribution"][name] = stats["pitch_distribution"].get(name, 0) + 1
        stats["unique_pitches"] = len(unique_pitches)
        if score.parts:
            stats["total_measures"] = len(measure_list(score.parts[0]))
        if stats["total_notes"] > 0:
            stats["average_duration"] = round(total_duration / stats["total_notes"], 2)
            if stats["total_measures"] > 0:
                stats["average_notes_per_measure"] = round(stats["total_notes"] / stats["total_measures"], 2)
        return {
            "statistics": stats,
            "summary": (
                f"Total: {stats['total_notes']} notes, {stats['unique_pitches']} unique pitches, "
                f"{stats['total_measures']} measures"
            ),
        }
    except Exception as exc:
        return {"error": f"Statistics analysis failed: {exc}", "statistics": {}}


ADVANCED_ANALYSES: dict[str, Callable[[Any], dict[str, Any]]] = {
    "cadences": analyze_cadences,
    "modulation": analyze_modulation,
    "voice_leading": analyze_voice_leading,
    "dissonance": analyze_dissonance,
    "harmonic_functions": analyze_harmonic_functions,
    "phrase_structure": analyze_phrase_structure,
    "texture_advanced": analyze_texture,
    "chromatic_analysis": analyze_chromatic,
    "statistics": analyze_complete_statistics,
}
