import json

from conftest import build_harmony_score, score_to_bytes, upload_score


def _upload(client):
    return upload_score(client, score_to_bytes(build_harmony_score()), "harmonia.musicxml")


def test_preflight_endpoint(client):
    media = _upload(client)
    response = client.post("/api/harmony/preflight", json={"media_id": media["media_id"]})
    assert response.status_code == 200
    data = response.get_json()
    assert data["pitch_state"] == "concert"
    assert data["time_unit"]["label"] == "4/4"
    assert data["leading_line"]["part_name"] == "Flauta"
    assert [part["name"] for part in data["parts"]] == ["Flauta", "Viola", "Contrabaixo"]
    assert any("music21" in entry for entry in data["provenance"]["software"])


def test_proposal_endpoint_and_state(client):
    media = _upload(client)
    response = client.post("/api/harmony/proposal", json={"media_id": media["media_id"]})
    assert response.status_code == 200
    payload = response.get_json()
    proposal = payload["proposal"]
    assert proposal["method"] == "script"
    assert proposal["key"] == "C major"
    assert [c["label"] for c in proposal["measures"][0]["chords"]] == ["C"]
    assert [c["label"] for c in proposal["measures"][1]["chords"]] == ["G7"]
    assert proposal["measures"][0]["chords"][0]["roman"] == "I"
    assert proposal["measures"][0]["chords"][0]["function"] == "T"
    assert payload["preflight"]["pitch_state"] == "concert"

    state = client.post("/api/harmony/state", json={"media_id": media["media_id"]}).get_json()["harmony"]
    assert set(state["states"]) == {"naive", "script"}
    assert state["states"]["script"]["meta"]["source"].startswith("acordes_tempo")
    assert state["states"]["naive"]["data"]["method"] == "naive"
    assert state["states"]["script"]["data"]["measures"][0]["chords"][0]["label"] == "C"


def test_proposal_roles_override(client):
    media = _upload(client)
    response = client.post(
        "/api/harmony/proposal",
        json={"media_id": media["media_id"], "melody_part": 1, "bass_parts": [2]},
    )
    assert response.status_code == 200
    roles = response.get_json()["proposal"]["roles"]
    assert roles == [
        {"index": 0, "name": "Flauta", "role": "inner"},
        {"index": 1, "name": "Viola", "role": "mel"},
        {"index": 2, "name": "Contrabaixo", "role": "bass"},
    ]
    # still proposes the same harmony for this clear-cut score
    assert [c["label"] for c in response.get_json()["proposal"]["measures"][0]["chords"]] == ["C"]


def test_proposal_invalid_inputs(client):
    media = _upload(client)
    media_id = media["media_id"]
    assert client.post("/api/harmony/proposal", json={"media_id": media_id, "melody_part": 99}).status_code == 400
    assert client.post("/api/harmony/proposal", json={"media_id": media_id, "bass_parts": "x"}).status_code == 400
    assert client.post("/api/harmony/proposal", json={"media_id": "0" * 32}).status_code == 404
    assert client.post("/api/harmony/proposal", json={}).status_code == 404
    assert client.post("/api/harmony/preflight", json={"file_path": "/etc/passwd"}).status_code == 404


def test_export_proposal(client):
    media = _upload(client)
    media_id = media["media_id"]
    missing = client.post("/api/harmony/export", json={"media_id": media_id, "format": "csv"})
    assert missing.status_code == 404

    client.post("/api/harmony/proposal", json={"media_id": media_id})
    csv_response = client.post("/api/harmony/export", json={"media_id": media_id, "format": "csv"})
    assert csv_response.status_code == 200
    assert "text/csv" in csv_response.headers["content-type"]
    text = csv_response.data.decode("utf-8")
    assert text.splitlines()[0].startswith("compasso,numero,formula")
    assert "C" in text and "G7" in text
    assert "V7" in text

    json_response = client.post("/api/harmony/export", json={"media_id": media_id, "format": "json"})
    assert json_response.status_code == 200
    data = json.loads(json_response.data)
    assert data["method"] == "script"

    bad = client.post("/api/harmony/export", json={"media_id": media_id, "format": "pdf"})
    assert bad.status_code == 400


def test_preflight_written_pitch_warning(client):
    score = build_harmony_score()
    for measure in score.parts[0].getElementsByClass("Measure"):
        for ks in measure.getElementsByClass("KeySignature"):
            ks.sharps = 2
    media = upload_score(client, score_to_bytes(score), "partitura_escrita.musicxml")
    data = client.post("/api/harmony/preflight", json={"media_id": media["media_id"]}).get_json()
    assert data["pitch_state"] == "written"
    assert data["warnings"]
    assert any("altura escrita" in warning for warning in data["warnings"])


# -- Phase 2: factual report and LLM reading --------------------------------


def _proposed(client):
    media = _upload(client)
    response = client.post("/api/harmony/proposal", json={"media_id": media["media_id"]})
    assert response.status_code == 200
    return media["media_id"]


def _configure_remote(client, model="fake-model"):
    response = client.post(
        "/settings",
        json={"agent": "remote", "remoteApiUrl": "http://localhost:1/v1", "remoteModel": model, "remoteApiKey": ""},
    )
    assert response.status_code == 200, response.get_json()


def _fake_reading_json(payload, *, cifras=None):
    import json as json_module
    import re

    indexes = [int(m) for m in re.findall(r"## Compasso \d+ \(índice (\d+)", payload)]
    compassos = []
    for index in indexes:
        if cifras is not None:
            compassos.append({"indice": index, "numero": index + 1, "tonalidade": "C major", "cifras": cifras(index)})
            continue
        cifra = "C" if index == 0 else "G7"
        compassos.append(
            {
                "indice": index,
                "numero": index + 1,
                "tonalidade": "C major",
                "cifras": [
                    {
                        "tempo": 0,
                        "cifra": cifra,
                        "grau": "I" if index == 0 else "V7",
                        "funcao": "T" if index == 0 else "D",
                        "comentario": "",
                        "alternativa": None,
                        "confianca": 0.9,
                    }
                ],
            }
        )
    return json_module.dumps({"compassos": compassos})


def test_report_endpoint_and_context(client):
    media = _upload(client)
    media_id = media["media_id"]
    assert client.post("/api/harmony/report", json={"media_id": media_id}).status_code == 404

    client.post("/api/harmony/proposal", json={"media_id": media_id})
    response = client.post(
        "/api/harmony/report",
        json={"media_id": media_id, "context": {"obra": "Autos Pastoris", "ato_cena": "Canto dos Anjos", "ignorado": "x"}},
    )
    assert response.status_code == 200
    data = response.get_json()
    assert len(data["hash"]) == 64
    assert "## Compasso 1 (índice 0; fórmula 4/4)" in data["markdown"]
    assert data["context"] == {"obra": "Autos Pastoris", "ato_cena": "Canto dos Anjos"}
    assert data["report"]["context"] == data["context"]

    # context persists for later calls
    second = client.post("/api/harmony/report", json={"media_id": media_id}).get_json()
    assert second["context"] == {"obra": "Autos Pastoris", "ato_cena": "Canto dos Anjos"}
    assert second["hash"] == data["hash"]


def test_llm_reading_with_fake_model(client, monkeypatch):
    import json as json_module

    media_id = _proposed(client)
    _configure_remote(client, "fake-model")
    report_hash_from_endpoint = client.post(
        "/api/harmony/report", json={"media_id": media_id, "context": {"obra": "Teste"}}
    ).get_json()["hash"]

    calls = []

    def fake_chat_completion(config, agent_type, messages, **kwargs):
        calls.append((agent_type, messages, kwargs))
        return _fake_reading_json(messages[1]["content"])

    monkeypatch.setattr("mial.routes.harmony.chat_completion", fake_chat_completion)
    response = client.post(
        "/api/harmony/llm-reading",
        json={"media_id": media_id, "agent_type": "remote", "context": {"obra": "Teste"}},
    )
    assert response.status_code == 200, response.get_json()
    data = response.get_json()
    reading = data["reading"]
    assert reading["method"] == "llm"
    assert [m["indice"] for m in reading["compassos"]] == [0, 1]
    assert reading["compassos"][0]["cifras"][0]["cifra"] == "C"
    assert reading["compassos"][1]["cifras"][0]["cifra"] == "G7"
    meta = data["meta"]
    assert meta["model"] == "fake-model"
    assert meta["agent_type"] == "remote"
    assert meta["prompt_version"] == "v1"
    assert len(meta["prompt_hash"]) == 64
    assert meta["report_hash"] == report_hash_from_endpoint
    assert meta["chunks"] == 1
    assert meta["context"] == {"obra": "Teste"}
    assert meta["temperature"] == 0.1

    assert len(calls) == 1
    agent_type, messages, kwargs = calls[0]
    assert agent_type == "remote"
    assert messages[0]["role"] == "system" and "Vocabulário fechado" in messages[0]["content"]
    assert "Relatório factual" in messages[1]["content"]
    assert "<score-partwise" not in messages[1]["content"]
    assert "Título" not in messages[1]["content"] or "Teste" in messages[1]["content"]
    assert kwargs["temperature"] == 0.1

    state = client.post("/api/harmony/state", json={"media_id": media_id}).get_json()["harmony"]
    assert set(state["states"]) == {"naive", "script", "llm"}
    assert state["states"]["llm"]["meta"]["report_hash"] == report_hash_from_endpoint
    assert state["states"]["llm"]["data"]["compassos"][1]["cifras"][0]["grau"] == "V7"


def test_llm_reading_splits_chunk_when_model_answers_empty(client, monkeypatch):
    media_id = _proposed(client)
    _configure_remote(client)
    calls = []

    def fake_chat_completion(config, agent_type, messages, **kwargs):
        user = messages[1]["content"]
        calls.append(user)
        if "índice 0" in user and "índice 1" in user:
            return ""  # thinking model exhausted its budget on the whole chunk
        return _fake_reading_json(user)

    monkeypatch.setattr("mial.routes.harmony.chat_completion", fake_chat_completion)
    response = client.post("/api/harmony/llm-reading", json={"media_id": media_id, "agent_type": "remote"})
    assert response.status_code == 200, response.get_json()
    data = response.get_json()
    assert len(data["reading"]["compassos"]) == 2
    assert data["meta"]["chunks"] == 3  # 1 empty attempt + 2 single-measure retries
    assert len(calls) == 3


def test_llm_reading_rejects_invalid_model_answer(client, monkeypatch):
    media_id = _proposed(client)
    _configure_remote(client)
    monkeypatch.setattr("mial.routes.harmony.chat_completion", lambda *a, **k: "não é JSON")

    response = client.post("/api/harmony/llm-reading", json={"media_id": media_id, "agent_type": "remote"})
    assert response.status_code == 502
    assert "inválida" in response.get_json()["error"]

    monkeypatch.setattr(
        "mial.routes.harmony.chat_completion",
        lambda *a, **k: _fake_reading_json(
            a[2][1]["content"],
            cifras=lambda index: [
                {"tempo": 0, "cifra": "Cadd9", "grau": "I", "funcao": "T", "comentario": "", "alternativa": None, "confianca": 0.9}
            ],
        ),
    )
    response = client.post("/api/harmony/llm-reading", json={"media_id": media_id, "agent_type": "remote"})
    assert response.status_code == 502
    assert "vocabulário fechado" in response.get_json()["error"]

    state = client.post("/api/harmony/state", json={"media_id": media_id}).get_json()["harmony"]
    assert "llm" not in state["states"]


def test_llm_reading_requires_proposal_and_valid_agent(client):
    assert client.post("/api/harmony/llm-reading", json={"media_id": "0" * 32}).status_code == 404
    media_id = _proposed(client)
    assert client.post("/api/harmony/llm-reading", json={"media_id": media_id, "agent_type": "x"}).status_code == 400
    assert client.post("/api/harmony/llm-reading", json={"media_id": media_id, "agent_type": "local"}).status_code == 400


# -- Phase 3: human revision, LLM correction and score export ---------------


def test_human_revision_and_final_reading(client):
    media_id = _proposed(client)
    assert client.post("/api/harmony/revision", json={"media_id": media_id, "indice": 0, "cifras": [{"tempo": 0, "cifra": "Am"}], "confirmado": True}).status_code == 200
    response = client.post(
        "/api/harmony/revision",
        json={"media_id": media_id, "indice": 0, "cifras": [{"tempo": 0, "cifra": "Am"}], "confirmado": True},
    )
    assert response.status_code == 200
    data = response.get_json()
    cifra = data["humana"]["measures"][0]["cifras"][0]
    assert cifra["cifra"] == "Am"
    assert cifra["grau"] == "vi" and cifra["funcao"] == "T"
    assert data["humana"]["measures"][0]["confirmado"] is True
    assert data["final"]["measures"][0]["origem"] == "humana"
    assert data["final"]["measures"][1]["origem"] == "script"

    second = client.post(
        "/api/harmony/revision",
        json={"media_id": media_id, "indice": 1, "cifras": [{"tempo": 0, "cifra": "G7/B"}], "confirmado": True},
    )
    assert second.status_code == 200
    cifra = second.get_json()["humana"]["measures"][1]["cifras"][0]
    assert cifra["cifra"] == "G7/B" and cifra["grau"] == "V6/5" and cifra["funcao"] == "D"

    cleared = client.post("/api/harmony/revision", json={"media_id": media_id, "indice": 1, "confirmado": False})
    assert cleared.status_code == 200
    assert [m["indice"] for m in cleared.get_json()["humana"]["measures"]] == [0]
    assert cleared.get_json()["final"]["measures"][1]["origem"] == "script"

    final = client.post("/api/harmony/final-reading", json={"media_id": media_id}).get_json()
    assert final["final"]["measures"][0]["origem"] == "humana"

    state = client.post("/api/harmony/state", json={"media_id": media_id}).get_json()["harmony"]
    assert set(state["states"]) == {"naive", "script", "humana"}


def test_human_revision_validation(client):
    media_id = _proposed(client)
    bad_cifra = client.post("/api/harmony/revision", json={"media_id": media_id, "indice": 0, "cifras": [{"tempo": 0, "cifra": "Cadd9"}], "confirmado": True})
    assert bad_cifra.status_code == 400 and "vocabulário" in bad_cifra.get_json()["error"]
    bad_tempo = client.post("/api/harmony/revision", json={"media_id": media_id, "indice": 0, "cifras": [{"tempo": 9, "cifra": "C"}], "confirmado": True})
    assert bad_tempo.status_code == 400
    bad_idx = client.post("/api/harmony/revision", json={"media_id": media_id, "indice": 99, "cifras": [], "confirmado": True})
    assert bad_idx.status_code == 400
    dup = client.post(
        "/api/harmony/revision",
        json={"media_id": media_id, "indice": 0, "cifras": [{"tempo": 0, "cifra": "C"}, {"tempo": 0, "cifra": "F"}], "confirmado": True},
    )
    assert dup.status_code == 400
    assert client.post("/api/harmony/revision", json={"media_id": "0" * 32, "indice": 0, "cifras": []}).status_code == 404
    assert client.post("/api/harmony/revision", json={"media_id": media_id}).status_code == 400


def test_llm_correction_enforces_human_measures(client, monkeypatch):
    media_id = _proposed(client)
    _configure_remote(client)
    no_human = client.post("/api/harmony/llm-correction", json={"media_id": media_id, "agent_type": "remote"})
    assert no_human.status_code == 400 and "Confirme" in no_human.get_json()["error"]

    client.post(
        "/api/harmony/revision",
        json={"media_id": media_id, "indice": 0, "cifras": [{"tempo": 0, "cifra": "F"}], "confirmado": True},
    )
    captured = []

    def fake_chat_completion(config, agent_type, messages, **kwargs):
        captured.append(messages[1]["content"])
        # the model disobeys on measure 0 (says C); server must keep the human F
        return _fake_reading_json(messages[1]["content"], cifras=lambda index: [
            {"tempo": 0, "cifra": "C" if index == 0 else "G7", "grau": "I" if index == 0 else "V7",
             "funcao": "T" if index == 0 else "D", "comentario": "", "alternativa": None, "confianca": 0.9}
        ])

    monkeypatch.setattr("mial.routes.harmony.chat_completion", fake_chat_completion)
    response = client.post("/api/harmony/llm-correction", json={"media_id": media_id, "agent_type": "remote"})
    assert response.status_code == 200, response.get_json()
    data = response.get_json()
    assert data["reading"]["compassos"][0]["cifras"][0]["cifra"] == "F"
    assert data["reading"]["compassos"][0]["cifras"][0]["grau"] == "IV"
    assert data["reading"]["compassos"][0]["cifras"][0]["funcao"] == "S"
    assert data["reading"]["compassos"][1]["cifras"][0]["cifra"] == "G7"
    meta = data["meta"]
    assert meta["correction"] is True
    assert meta["confirmed_measures"] == 1
    assert len(meta["humana_hash"]) == 64
    assert "Leituras confirmadas pelo investigador" in captured[0]
    assert "t1 F → grau IV, função S" in captured[0]
    state = client.post("/api/harmony/state", json={"media_id": media_id}).get_json()["harmony"]
    assert "humana" in state["states"] and "llm" in state["states"]


def test_export_score_musicxml(client):
    assert client.post("/api/harmony/export-score", json={"media_id": "0" * 32, "format": "musicxml"}).status_code == 404
    media_id = _proposed(client)
    response = client.post("/api/harmony/export-score", json={"media_id": media_id, "format": "musicxml"})
    assert response.status_code == 200
    assert "application/xml" in response.headers["Content-Type"]
    assert "harmonia.musicxml" in response.headers["Content-Disposition"]
    import xml.etree.ElementTree as ET

    root = ET.fromstring(response.data)
    measures = root.findall("part")[0].findall("measure")
    first = measures[0].find("harmony")
    second = measures[1].find("harmony")
    assert first is not None and second is not None
    assert first.findtext("root/root-step") == "C" and first.findtext("kind") == "major"
    assert second.findtext("root/root-step") == "G" and second.findtext("kind") == "dominant"

    client.post(
        "/api/harmony/revision",
        json={"media_id": media_id, "indice": 0, "cifras": [{"tempo": 0, "cifra": "Am"}], "confirmado": True},
    )
    response = client.post("/api/harmony/export-score", json={"media_id": media_id, "format": "musicxml"})
    root = ET.fromstring(response.data)
    first = root.findall("part")[0].findall("measure")[0].find("harmony")
    assert first.findtext("root/root-step") == "A" and first.findtext("kind") == "minor"

    assert client.post("/api/harmony/export-score", json={"media_id": media_id, "format": "pdf"}).status_code == 400
    assert client.post("/api/harmony/export-score", json={"media_id": media_id, "format": "musicxml", "part_index": 99}).status_code == 400


def test_export_score_mscz(client):
    media_id = _proposed(client)
    response = client.post("/api/harmony/export-score", json={"media_id": media_id, "format": "mscz"})
    if response.status_code == 400 and "MuseScore" in response.get_json().get("error", ""):
        pytest.skip("MuseScore CLI not available in this environment")
    assert response.status_code == 200, response.get_json()
    import io
    import zipfile

    assert "harmonia.mscz" in response.headers["Content-Disposition"]
    assert zipfile.is_zipfile(io.BytesIO(response.data))
    with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
        score_name = next(name for name in archive.namelist() if name.endswith(".mscx"))
        assert "Harmony" in archive.read(score_name).decode("utf-8", errors="replace")


def test_annotated_score_endpoint(client):
    import xml.etree.ElementTree as ET

    assert client.post("/api/harmony/annotated-score", json={"media_id": "0" * 32}).status_code == 404
    media_id = _proposed(client)

    full = client.post("/api/harmony/annotated-score", json={"media_id": media_id})
    assert full.status_code == 200
    data = full.get_json()
    assert data["scope"] == "full" and data["part_name"] == "Flauta"
    assert "<harmony>" in data["musicxml"]
    root = ET.fromstring(data["musicxml"])
    assert len(root.findall("part")) == 3

    part = client.post("/api/harmony/annotated-score", json={"media_id": media_id, "scope": "part"})
    root = ET.fromstring(part.get_json()["musicxml"])
    assert len(root.findall("part")) == 1
    assert len(root.findall("part-list/score-part")) == 1
    assert root.findall("part")[0].findall("measure")[0].find("harmony") is not None

    draft = client.post(
        "/api/harmony/annotated-score",
        json={"media_id": media_id, "scope": "part", "draft": [{"indice": 0, "cifras": [{"tempo": 0, "cifra": "Bb/D"}]}]},
    )
    assert draft.status_code == 200
    root = ET.fromstring(draft.get_json()["musicxml"])
    harmony = root.findall("part")[0].findall("measure")[0].find("harmony")
    assert harmony.findtext("root/root-step") == "B" and harmony.findtext("bass/bass-step") == "D"

    bad = client.post(
        "/api/harmony/annotated-score",
        json={"media_id": media_id, "scope": "part", "draft": [{"indice": 0, "cifras": [{"tempo": 0, "cifra": "Cadd9"}]}]},
    )
    assert bad.status_code == 400
    assert client.post("/api/harmony/annotated-score", json={"media_id": media_id, "scope": "x"}).status_code == 400
