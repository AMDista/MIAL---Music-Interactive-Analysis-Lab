import io
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from conftest import build_harmony_score, score_to_bytes
from mial.analysis.harmony import analyse_harmony
from mial.analysis.score_export import (
    ExportError,
    annotate_cifra,
    build_annotated_musicxml,
    combine_reading,
    convert_musicxml_to_mscz,
    key_pc_and_mode,
    parse_cifra,
)


def _proposal():
    content = score_to_bytes(build_harmony_score())
    with tempfile.NamedTemporaryFile(suffix=".musicxml", delete=False) as tmp:
        path = Path(tmp.name)
        tmp.write(content)
    from music21 import converter

    score = converter.parse(str(path))
    proposal = analyse_harmony(score)
    return proposal, path


def test_parse_cifra_closed_vocabulary():
    parsed = parse_cifra("C")
    assert parsed["root_pc"] == 0 and parsed["kind"] == "" and parsed["kind_musicxml"] == "major"
    parsed = parse_cifra("Bbm")
    assert parsed["root_pc"] == 10 and parsed["root_step"] == "B" and parsed["root_alter"] == -1
    assert parsed["kind"] == "m" and parsed["kind_musicxml"] == "minor"
    parsed = parse_cifra("G7/B")
    assert parsed["root_pc"] == 7 and parsed["kind"] == "7" and parsed["bass_pc"] == 11 and parsed["cifra"] == "G7/B"
    parsed = parse_cifra("Gbdim/D")
    assert parsed["root_pc"] == 6 and parsed["bass_pc"] == 2 and parsed["kind"] == "dim"
    assert parse_cifra("N.C.")["cifra"] == "N.C."
    assert parse_cifra("B♭m")["cifra"] == "Bbm"
    for bad in ("Cadd9", "Hm", "Cmaj7", "C/E/G", "", "G7sus4"):
        with pytest.raises(ExportError):
            parse_cifra(bad)


def test_annotate_cifra_derives_degree_and_function():
    info = annotate_cifra("C", 0, "major")
    assert (info["grau"], info["funcao"]) == ("I", "T")
    info = annotate_cifra("G7", 0, "major")
    assert (info["grau"], info["funcao"]) == ("V7", "D")
    info = annotate_cifra("Am", 0, "major")
    assert (info["grau"], info["funcao"]) == ("vi", "T")
    info = annotate_cifra("Dm", 0, "major")
    assert (info["grau"], info["funcao"]) == ("ii", "S")
    info = annotate_cifra("Gm", 7, "minor")
    assert (info["grau"], info["funcao"]) == ("i", "T")
    info = annotate_cifra("D7", 7, "minor")
    assert (info["grau"], info["funcao"]) == ("V7", "D")
    info = annotate_cifra("C/E", 0, "major")
    assert info["grau"] == "I6"
    info = annotate_cifra("C6", 0, "major")
    assert info["grau"] == "I6"
    assert annotate_cifra("C", 0, "major", funcao="S")["funcao"] == "S"
    with pytest.raises(ExportError):
        annotate_cifra("Cadd9", 0, "major")


def test_key_context():
    assert key_pc_and_mode({"key_tonic": "G", "key_mode": "minor"}) == (7, "minor")
    assert key_pc_and_mode({"key_tonic": "C", "key_mode": "major"}) == (0, "major")
    assert key_pc_and_mode({}) == (0, "major")


def test_combine_reading_precedence():
    proposal, path = _proposal()
    path.unlink(missing_ok=True)
    script = combine_reading(proposal)
    assert [m["origem"] for m in script["measures"]] == ["script", "script"]
    assert script["measures"][0]["cifras"][0]["cifra"] == "C"
    assert script["measures"][1]["cifras"][0]["cifra"] == "G7"

    llm = {
        "compassos": [
            {"indice": 0, "cifras": [{"tempo": 0, "cifra": "Am", "grau": "vi", "funcao": "T", "comentario": "x", "confianca": 0.8, "alternativa": None}]},
            {"indice": 1, "cifras": [{"tempo": 0, "cifra": "G7", "grau": "V7", "funcao": "D", "comentario": "", "confianca": 0.9, "alternativa": None}]},
        ]
    }
    combined = combine_reading(proposal, llm)
    assert [m["origem"] for m in combined["measures"]] == ["llm", "llm"]
    assert combined["measures"][0]["cifras"][0]["cifra"] == "Am"

    humana = [{"indice": 0, "numero": 1, "confirmado": True, "cifras": [{"tempo": 0, "cifra": "F", "grau": "IV", "funcao": "S", "comentario": ""}]}]
    combined = combine_reading(proposal, llm, humana)
    assert [m["origem"] for m in combined["measures"]] == ["humana", "llm"]
    assert combined["measures"][0]["confirmado"] is True
    assert combined["measures"][0]["cifras"][0]["cifra"] == "F"
    assert combined["measures"][1]["confirmado"] is False


def test_build_annotated_musicxml_inserts_harmony_elements():
    proposal, path = _proposal()
    try:
        final = combine_reading(proposal)
        # also add a chord change on beat 3 of measure 1 to check mid-measure placement
        final["measures"][0]["cifras"] = [
            {"tempo": 0, "cifra": "C", "grau": "I", "funcao": "T", "comentario": ""},
            {"tempo": 2, "cifra": "F", "grau": "IV", "funcao": "S", "comentario": ""},
        ]
        xml_bytes = build_annotated_musicxml(path, final, part_index=0)
        root = ET.fromstring(xml_bytes)
        measures = root.findall("part")[0].findall("measure")
        first_children = [child.tag for child in list(measures[0])]
        harmonies = [child for child in measures[0] if child.tag == "harmony"]
        assert len(harmonies) == 2
        assert harmonies[0].findtext("root/root-step") == "C"
        assert harmonies[0].findtext("kind") == "major"
        assert harmonies[1].findtext("root/root-step") == "F"
        # the first harmony is placed at the start of the measure, the second before the third note
        note_indices = [i for i, tag in enumerate(first_children) if tag == "note"]
        first_harmony_index = first_children.index("harmony")
        second_harmony_index = first_children.index("harmony", first_harmony_index + 1)
        assert first_harmony_index < note_indices[0]
        assert note_indices[1] < second_harmony_index < note_indices[2]
        second_measure_harmonies = [child for child in measures[1] if child.tag == "harmony"]
        assert len(second_measure_harmonies) == 1
        assert second_measure_harmonies[0].findtext("root/root-step") == "G"
        assert second_measure_harmonies[0].findtext("kind") == "dominant"
        # the rest of the part is untouched: original note count per measure preserved
        assert len([c for c in measures[0] if c.tag == "note"]) == 4
    finally:
        path.unlink(missing_ok=True)


def test_build_annotated_xml_with_inversion_and_bass():
    proposal, path = _proposal()
    try:
        final = combine_reading(proposal)
        final["measures"][0]["cifras"] = [{"tempo": 0, "cifra": "C/G", "grau": "I6/4", "funcao": "T", "comentario": ""}]
        xml_bytes = build_annotated_musicxml(path, final, part_index=0)
        root = ET.fromstring(xml_bytes)
        harmony = root.findall("part")[0].findall("measure")[0].find("harmony")
        assert harmony.findtext("bass/bass-step") == "G"
    finally:
        path.unlink(missing_ok=True)


def test_build_annotated_xml_rejects_bad_part():
    proposal, path = _proposal()
    try:
        final = combine_reading(proposal)
        with pytest.raises(ExportError):
            build_annotated_musicxml(path, final, part_index=99)
    finally:
        path.unlink(missing_ok=True)


@pytest.mark.skipif(shutil.which("mscore") is None, reason="MuseScore CLI not installed")
def test_convert_musicxml_to_mscz():
    proposal, path = _proposal()
    try:
        final = combine_reading(proposal)
        xml_bytes = build_annotated_musicxml(path, final, part_index=0)
        try:
            mscz = convert_musicxml_to_mscz(xml_bytes, timeout=120)
        except ExportError as exc:
            pytest.skip(f"MuseScore conversion unavailable in this environment: {exc}")
        assert zipfile.is_zipfile(io.BytesIO(mscz))
        with zipfile.ZipFile(io.BytesIO(mscz)) as archive:
            names = archive.namelist()
            score_name = next(name for name in names if name.endswith(".mscx"))
            mscx = archive.read(score_name).decode("utf-8", errors="replace")
        assert "Harmony" in mscx
    finally:
        path.unlink(missing_ok=True)
