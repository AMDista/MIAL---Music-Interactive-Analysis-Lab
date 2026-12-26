from music21 import converter

from conftest import build_score
from mial.analysis.symmetry import analyze_symmetry, analyze_symmetry_serial, analyze_symmetry_tonal


def _score(parts, **kwargs):
    return converter.parseData(build_score(parts, **kwargs).decode("utf-8"), format="musicxml")


def test_retrograde_found_as_occurrence():
    # [C D E F] ... [F E D C]: the old positional comparison returned 0%.
    score = _score({"Flute": ["C4", "D4", "E4", "F4", "C4", "D4", "E4", "F4", "F4", "E4", "D4", "C4"]})
    result = analyze_symmetry_tonal(score, 0, motif_length=4)
    sym = result["symmetry"]
    assert sym["retrograde_measures"] == [3]
    assert sym["retrograde_score"] == 33.33
    assert sym["occurrences"]["R"]["count"] == 1
    assert sym["occurrences"]["R"]["items"][0]["start_measure"] == 3
    assert sym["occurrences"]["R"]["items"][0]["end_measure"] == 3
    assert sym["motif"]["length"] == 4
    assert sym["motif"]["pitch_classes"] == [0, 2, 4, 5]
    assert "R=" in result["summary"]


def test_tonal_inversion_and_ri_occurrences():
    motif = ["C4", "E4", "G4", "C5"]           # pcs 0,4,7,0 (opening motif)
    scale = ["C4", "D4", "E4", "F4", "G4", "A4", "B4", "C5"]
    inverted = ["C4", "G#4", "F4", "C5"]       # (2*0 - pc) % 12 -> 0,8,5,0
    ri = ["C5", "F4", "G#4", "C4"]             # inversion of the reversed motif
    retro = ["C5", "G4", "E4", "C4"]
    score = _score({"Flute": motif + scale + inverted + ri + retro})
    key_sig = score.analyze("key")
    assert key_sig.tonic.name == "C", f"unexpected key {key_sig}"

    result = analyze_symmetry_tonal(score, 0, motif_length=4)
    sym = result["symmetry"]
    assert sym["tonic_pitch_class"] == 0
    assert sym["inversion_measures"] == [4]
    assert sym["ri_measures"] == [5]
    assert sym["retrograde_measures"] == [6]
    assert sym["inversion_score"] == 16.67
    assert sym["retrograde_inversion_score"] == 16.67
    assert sym["retrograde_score"] == 16.67


def test_identical_position_does_not_count_as_retrograde():
    # [C D E F] alone is neither its own retrograde nor equal to it positionally.
    score = _score({"Flute": ["C4", "D4", "E4", "F4"]})
    result = analyze_symmetry_tonal(score, 0, motif_length=4)
    assert result["symmetry"]["retrograde_score"] == 0
    assert result["symmetry"]["retrograde_measures"] == []


def test_serial_row_forms():
    names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    pcs = [7, 11, 3, 10, 8, 4, 9, 1, 0, 6, 2, 5]  # asymmetric row: forms do not collide

    def row_to_notes(pcs_list):
        return [f"{names[pc]}4" for pc in pcs_list]

    prime = row_to_notes(pcs)
    retrograde = row_to_notes(list(reversed(pcs)))
    inversion = row_to_notes([(-pc) % 12 for pc in pcs])
    retrograde_inversion = row_to_notes(list(reversed([(-pc) % 12 for pc in pcs])))
    score = _score({"Piano": prime + retrograde + inversion + retrograde_inversion})

    result = analyze_symmetry_serial(score, 0)
    sym = result["symmetry"]
    assert sym["method"] == "serial"
    assert sym["row"]["valid"] is True
    assert sym["prime_score"] == 25.0
    assert sym["retrograde_score"] == 25.0
    assert sym["inversion_score"] == 25.0
    assert sym["retrograde_inversion_score"] == 25.0
    forms = {item["form"] for item in sym["forms_found"]}
    assert forms == {"P0", "R0", "I0", "RI0"}
    assert sym["prime_measures"] == [1, 2, 3]
    assert sym["retrograde_measures"] == [4, 5, 6]
    assert sym["inversion_measures"] == [7, 8, 9]
    assert sym["ri_measures"] == [10, 11, 12]


def test_dispatch_and_short_part():
    score = _score({"Flute": ["C4", "D4"]})
    tonal = analyze_symmetry(score, 0, environment="tonal")
    assert tonal["symmetry"]["retrograde_score"] == 0
    assert "Too short" in tonal["summary"]
    serial = analyze_symmetry(score, 0, environment="serial")
    assert "Too short" in serial["summary"]


def test_invalid_part_index():
    score = _score({"Flute": ["C4", "D4", "E4", "F4"]})
    result = analyze_symmetry_tonal(score, 5)
    assert "error" in result
    assert "out of range" in result["error"]
