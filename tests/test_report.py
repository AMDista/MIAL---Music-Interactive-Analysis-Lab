import json
import tempfile
from pathlib import Path

import pytest
from music21 import converter

from conftest import build_harmony_score, score_to_bytes
from mial.analysis.harmony import analyse_harmony
from mial.analysis.llm_reading import (
    ReadingError,
    chunk_measure_indexes,
    parse_llm_json,
    validate_reading,
)
from mial.analysis.preflight import run_preflight
from mial.analysis.report import (
    build_harmony_report,
    clean_context,
    load_prompt_template,
    render_harmony_report,
    report_hash,
)


def _proposal():
    content = score_to_bytes(build_harmony_score())
    with tempfile.NamedTemporaryFile(suffix=".musicxml", delete=False) as tmp:
        tmp.write(content)
        path = Path(tmp.name)
    score = converter.parse(str(path))
    preflight = run_preflight(score, path, "harmonia.musicxml")
    path.unlink(missing_ok=True)
    return analyse_harmony(score), preflight


def _reading_payload():
    return {
        "compassos": [
            {
                "indice": 0,
                "numero": 1,
                "tonalidade": "C major",
                "cifras": [
                    {"tempo": 0, "cifra": "C", "grau": "I", "funcao": "T", "comentario": "", "alternativa": None, "confianca": 0.95}
                ],
            },
            {
                "indice": 1,
                "numero": 2,
                "tonalidade": "C major",
                "cifras": [
                    {"tempo": 0, "cifra": "G7", "grau": "V7", "funcao": "D", "comentario": "", "alternativa": None, "confianca": 0.9}
                ],
            },
        ]
    }


def test_report_structure_and_hash():
    proposal, preflight = _proposal()
    report = build_harmony_report(proposal, preflight, {"obra": "Teste", "estranho": "x"}, title="Harmonia Teste", media_id="a" * 32)
    assert report["title"] == "Harmonia Teste"
    assert report["key"] == "C major"
    assert report["time_unit"] == "4/4"
    assert report["leading_line"] == "Flauta"
    assert report["context"] == {"obra": "Teste"}
    assert len(report["measures"]) == 2
    first_beat = report["measures"][0]["beats"][0]
    assert "C5" in first_beat["melody"]
    assert "C2" in first_beat["accompaniment"]
    assert first_beat["script_label"] == "C"
    assert first_beat["candidates"][0]["label"] == "C"
    digest = report_hash(report)
    assert len(digest) == 64
    assert digest == report_hash(build_harmony_report(proposal, preflight, {"obra": "Teste"}, title="Harmonia Teste", media_id="a" * 32))
    with_context = build_harmony_report(proposal, preflight, {"obra": "Outra"}, title="Harmonia Teste", media_id="a" * 32)
    assert report_hash(with_context) != digest


def test_report_markdown_and_chunks():
    proposal, preflight = _proposal()
    report = build_harmony_report(proposal, preflight, title="Harmonia Teste")
    markdown = render_harmony_report(report)
    assert "## Compasso 1 (índice 0; fórmula 4/4)" in markdown
    assert "t1 [melodia: C5]" in markdown
    assert "acompanhamento:" in markdown
    assert "ingénuo=C" in markdown
    assert "proposta do script: 0: C I T" in markdown
    assert chunk_measure_indexes(report) == [[0, 1]]
    chunks = chunk_measure_indexes(report, max_chars=250)
    assert len(chunks) == 2
    assert chunks[0] == [0] and chunks[1] == [1]
    partial = render_harmony_report(report, measure_indexes=[1])
    assert "## Compasso 1" not in partial and "## Compasso 2" in partial
    assert "Intervalo deste relatório: 1 compasso(s)" in partial


def test_prompt_template_is_versioned():
    text, version, digest = load_prompt_template()
    assert version == "v1"
    assert len(digest) == 64
    assert "Vocabulário fechado de cifras" in text
    assert "apenas** com JSON válido" in text


def test_parse_llm_json_is_tolerant_to_fences_and_prose():
    payload = {"compassos": []}
    assert parse_llm_json("```json\n" + json.dumps(payload) + "\n```") == payload
    assert parse_llm_json("Aqui vai:\n" + json.dumps(payload) + "\nObrigado.") == payload
    with pytest.raises(ReadingError):
        parse_llm_json("sem json")
    with pytest.raises(ReadingError):
        parse_llm_json("")
    with pytest.raises(ReadingError):
        parse_llm_json('{"outra": []}')


def test_validate_reading_accepts_and_normalises():
    proposal, preflight = _proposal()
    report = build_harmony_report(proposal, preflight, title="Harmonia Teste")
    validated = validate_reading(_reading_payload(), report, {0, 1})
    assert [m["indice"] for m in validated["compassos"]] == [0, 1]
    assert validated["compassos"][1]["cifras"][0]["cifra"] == "G7"
    assert validated["compassos"][0]["cifras"][0]["funcao"] == "T"
    # flat written as unicode ♭ is normalised to b; lowercase function is normalised
    payload = _reading_payload()
    payload["compassos"][0]["cifras"][0]["cifra"] = "B♭m"
    payload["compassos"][0]["cifras"][0]["funcao"] = "t"
    validated = validate_reading(payload, report, {0, 1})
    assert validated["compassos"][0]["cifras"][0]["cifra"] == "Bbm"


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda p: p["compassos"][0]["cifras"][0].update({"cifra": "Cadd9"}), "vocabulário fechado"),
        (lambda p: p["compassos"][0]["cifras"][0].update({"cifra": "Hm"}), "vocabulário fechado"),
        (lambda p: p["compassos"][0]["cifras"][0].update({"funcao": "X"}), "Função inválida"),
        (lambda p: p["compassos"][0]["cifras"][0].update({"tempo": 9}), "fora do compasso"),
        (lambda p: p["compassos"].pop(), "em falta"),
        (lambda p: p["compassos"].append(dict(p["compassos"][0])), "mais de uma vez"),
        (lambda p: p["compassos"][0].update({"indice": 7}), "desconhecido"),
        (lambda p: p["compassos"][0].update({"cifras": []}), "não trouxe cifras"),
    ],
)
def test_validate_reading_rejects_protocol_breaks(mutate, message):
    proposal, preflight = _proposal()
    report = build_harmony_report(proposal, preflight, title="Harmonia Teste")
    payload = _reading_payload()
    mutate(payload)
    with pytest.raises(ReadingError) as excinfo:
        validate_reading(payload, report, {0, 1})
    assert message in str(excinfo.value).lower() or message in str(excinfo.value)


def test_clean_context_bounds():
    assert clean_context(None) == {}
    assert clean_context({"obra": "  X  ", "outro": "y", "ato_cena": ""}) == {"obra": "X"}
    long_text = clean_context({"contexto_dramatico": "a" * 2000})["contexto_dramatico"]
    assert len(long_text) == 600
