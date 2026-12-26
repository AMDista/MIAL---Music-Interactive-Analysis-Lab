import pytest
from music21 import key as m21key
from music21 import converter

from conftest import build_harmony_score, score_to_bytes
from mial.analysis.harmony import (
    HarmonyError,
    analyse_harmony,
    annotate_chords,
    chord_label,
    reduce_measure,
    role_for,
    roman_and_function,
)
from mial.analysis.preflight import find_leading_line, run_preflight


def _parsed():
    import tempfile, os
    from pathlib import Path

    content = score_to_bytes(build_harmony_score())
    with tempfile.NamedTemporaryFile(suffix=".musicxml", delete=False) as tmp:
        tmp.write(content)
        path = tmp.name
    try:
        return converter.parse(path), Path(path)
    except Exception:
        os.unlink(path)
        raise


def test_roles_by_instrument_name():
    assert role_for("Flauta Transversal") == "mel"
    assert role_for("Violino 1") == "mel"
    assert role_for("Contrabaixo") == "bass"
    assert role_for("Rabecão") == "bass"
    assert role_for("Trompa em Fá") == "inner"


def test_chord_labels_use_key_accidentals():
    assert chord_label(7, "m", -2) == "Gm"
    assert chord_label(10, "", -2) == "Bb"
    assert chord_label(1, "7", 2) == "C#7"
    assert chord_label(0, "", 0, bass=4) == "C/E"


def test_proposal_c_major_to_g7():
    score, path = _parsed()
    proposal = analyse_harmony(score)
    measures = proposal["measures"]
    assert len(measures) == 2
    assert [c["label"] for c in measures[0]["chords"]] == ["C"]
    assert [c["label"] for c in measures[1]["chords"]] == ["G7"]
    assert measures[0]["chords"][0]["roman"] == "I"
    assert measures[0]["chords"][0]["function"] == "T"
    assert measures[1]["chords"][0]["roman"] == "V7"
    assert measures[1]["chords"][0]["function"] == "D"
    # naive (chordify) reading is stored per beat alongside the script reading
    assert measures[0]["beats"][0]["naive"].startswith("C")
    assert measures[0]["beats"][0]["script_label"] == "C"
    assert measures[0]["beats"][3]["script_label"] == "C"
    assert proposal["key"] == "C major"
    assert [r["role"] for r in proposal["roles"]] == ["mel", "inner", "bass"]
    assert proposal["measures"][0]["beats"][0]["candidates"][0]["label"] == "C"
    path.unlink(missing_ok=True)


def test_roles_override_changes_weights():
    score, _path = _parsed()
    default = analyse_harmony(score)
    override = analyse_harmony(score, roles_override={0: "inner", 1: "mel"})
    assert override["roles"][0]["role"] == "inner"
    assert override["roles"][1]["role"] == "mel"
    assert [r["role"] for r in default["roles"]] == ["mel", "inner", "bass"]


def test_reduction_rules():
    measure = {
        "beats": [
            {"beat": 0, "off": 0.0, "best": [(0.9, 0, "")], "acc": True, "bass_pc": 0},
            {"beat": 1, "off": 1.0, "best": [(0.8, 0, ""), (0.75, 7, "")], "acc": True, "bass_pc": 0},
            {"beat": 2, "off": 2.0, "best": [(0.6, 5, ""), (0.2, 0, "")], "acc": True, "bass_pc": 5},
            {"beat": 3, "off": 3.0, "best": [(0.2, 7, "")], "acc": True, "bass_pc": 7},
        ]
    }
    chords, current = reduce_measure(measure, None)
    assert [c["root"] for c in chords] == [0, 5]
    assert current == (5, "")
    # a beat with only the melody does not introduce a new chord
    melody_only = {
        "beats": [
            {"beat": 0, "off": 0.0, "best": [(0.9, 0, "")], "acc": True, "bass_pc": 0},
            {"beat": 1, "off": 1.0, "best": [(0.9, 7, "")], "acc": False, "bass_pc": 7},
        ]
    }
    chords, _ = reduce_measure(melody_only, None)
    assert [c["root"] for c in chords] == [0]


def test_roman_function_and_inversions():
    # C major
    assert roman_and_function(0, "", 0, 0, "major")["roman"] == "I"
    assert roman_and_function(0, "", 0, 0, "major")["function"] == "T"
    assert roman_and_function(7, "7", 7, 0, "major") == {
        "roman": "V7", "degree": 5, "accidental": "", "quality": "7", "inversion": 0, "function": "D",
    }
    assert roman_and_function(5, "", 5, 0, "major")["function"] == "S"
    assert roman_and_function(2, "m", 2, 0, "major")["roman"] == "ii"
    assert roman_and_function(9, "m", 9, 0, "major")["roman"] == "vi"
    assert roman_and_function(0, "", 4, 0, "major")["roman"] == "I6"
    assert roman_and_function(0, "", 7, 0, "major")["roman"] == "I6/4"
    assert roman_and_function(7, "7", 11, 0, "major")["roman"] == "V6/5"
    assert roman_and_function(0, "", 2, 0, "major")["roman"] == "I/D"
    assert roman_and_function(7, "m", 7, 7, "minor")["roman"] == "i"
    assert roman_and_function(10, "", 10, 7, "minor")["roman"] == "III"
    assert roman_and_function(3, "", 3, 7, "minor")["roman"] == "VI"
    assert roman_and_function(5, "", 5, 7, "minor")["roman"] == "VII"
    # Neapolitan in minor: root a semitone above the tonic
    assert roman_and_function(8, "", 8, 7, "minor")["roman"] == "♭II"


def test_six_four_cadential_counts_as_dominant():
    measures = [
        {
            "idx": 0,
            "number": 1,
            "chords": [
                {"off": 0.0, "root": 0, "kind": "", "bass": 7},   # I6/4
                {"off": 2.0, "root": 7, "kind": "", "bass": 7},   # V
            ],
        }
    ]
    annotate_chords(measures, m21key.Key("C"))
    first, second = measures[0]["chords"]
    assert first["roman"] == "I6/4"
    assert first["function"] == "D"
    assert first.get("function_note") == "6/4 cadencial"
    assert second["function"] == "D"


def test_six_four_prolonging_tonic_stays_tonic():
    measures = [
        {
            "idx": 0,
            "number": 1,
            "chords": [
                {"off": 0.0, "root": 0, "kind": "", "bass": 7},   # I6/4 followed by I6
                {"off": 2.0, "root": 0, "kind": "", "bass": 4},
            ],
        }
    ]
    annotate_chords(measures, m21key.Key("C"))
    assert measures[0]["chords"][0]["function"] == "T"


def test_preflight_concert_pitch_and_leading_line():
    score, path = _parsed()
    info = run_preflight(score, path, "harmonia.musicxml")
    assert info["pitch_state"] == "concert"
    assert info["key_signatures"] == [0]
    assert info["time_unit"]["label"] == "4/4"
    assert info["time_unit"]["beat_quarter"] == 1.0
    assert info["leading_line"]["part_index"] == 0
    assert info["leading_line"]["part_name"] == "Flauta"
    assert info["provenance"]["omr_suspect"] is False
    assert info["warnings"] == []
    path.unlink(missing_ok=True)


def test_preflight_written_pitch_with_transposing_part():
    score = build_harmony_score()
    # Give the flute a different key signature to simulate a written-pitch score
    flute_measures = list(score.parts[0].getElementsByClass("Measure"))
    for measure in flute_measures:
        for ks in measure.getElementsByClass("KeySignature"):
            ks.sharps = 2
    info = run_preflight(score, path=__import__("pathlib").Path("x.musicxml"), filename="omr_scan.musicxml")
    assert info["pitch_state"] == "written"
    assert info["warnings"]
    assert any("altura escrita" in warning for warning in info["warnings"])
    assert info["provenance"]["omr_suspect"] is True


def test_leading_line_by_coincidence():
    score = build_harmony_score()
    # Copy the flute line into a new horn part an octave lower: both coincide in pitch class
    import copy

    horn = copy.deepcopy(score.parts[0])
    horn.partName = "Trompa"
    for element in horn.recurse().notes:
        element.pitch.midi -= 12
    score.append(horn)
    leading = find_leading_line(score)
    assert leading["part_index"] in (0, 3)
    assert len(leading["support"]) >= 1


def test_empty_score_raises():
    from music21 import stream

    with pytest.raises(HarmonyError):
        analyse_harmony(stream.Score())
