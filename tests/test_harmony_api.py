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
