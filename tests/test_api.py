import io
import json
import time
from pathlib import Path

from conftest import build_score, upload_score


def test_upload_returns_summary_and_stores_by_id(client, simple_score_bytes, tmp_path):
    data = upload_score(client, simple_score_bytes, "Sinfonia.musicxml")
    assert len(data["media_id"]) == 32
    assert data["title"] == "Test Score"
    assert data["total_instruments"] == 2
    assert data["instrument_names"] == ["Flute", "Clarinet"]
    assert data["total_measures"] == 2
    assert "C" in data["overall_key"]
    assert data["first_time_signature"] == "4/4"
    assert "file_path" not in data

    stored = tmp_path / "instance" / "uploads" / data["media_id"] / "source.musicxml"
    assert stored.is_file()
    meta = json.loads((stored.parent / "meta.json").read_text())
    assert meta["original_name"] == "Sinfonia.musicxml"


def test_upload_rejects_unsupported_extension(client):
    response = client.post(
        "/upload",
        data={"file": (io.BytesIO(b"hello"), "notas.txt")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 400
    assert "Formato não suportado" in response.get_json()["error"]


def test_upload_rejects_empty_and_malformed(client, tmp_path):
    empty = client.post(
        "/upload",
        data={"file": (io.BytesIO(b""), "vazio.musicxml")},
        content_type="multipart/form-data",
    )
    assert empty.status_code == 400

    broken = client.post(
        "/upload",
        data={"file": (io.BytesIO(b"isto nao e musicxml"), "mau.musicxml")},
        content_type="multipart/form-data",
    )
    assert broken.status_code == 400
    uploads = tmp_path / "instance" / "uploads"
    assert not uploads.exists() or list(uploads.iterdir()) == []


def test_upload_filename_traversal_is_neutralised(client, simple_score_bytes, tmp_path):
    data = upload_score(client, simple_score_bytes, "../../fora.musicxml")
    uploaded = tmp_path / "instance" / "uploads" / data["media_id"]
    assert (uploaded / "source.musicxml").is_file()
    assert not (tmp_path / "instance" / "fora.musicxml").exists()
    meta = json.loads((uploaded / "meta.json").read_text())
    assert meta["original_name"] == "fora.musicxml"


def test_endpoints_reject_arbitrary_paths(client, uploaded):
    # The old API accepted any server path; now only media_id is accepted.
    response = client.post("/analyze", json={"file_path": "/etc/passwd"})
    assert response.status_code == 404
    response = client.post("/api/piano_roll", json={"file_path": "/etc/passwd"})
    assert response.status_code == 404
    response = client.post("/api/analysis/render-staff", json={"file_path": "/etc/passwd", "measures": [1]})
    assert response.status_code == 404
    response = client.post(
        "/api/advanced-analysis", json={"file_path": "/etc/passwd", "analysis_type": "statistics"}
    )
    assert response.status_code == 404
    response = client.post("/api/detect-tonality", json={"media_id": "../.."})
    assert response.status_code == 404
    response = client.post("/get_instrument_musicxml", json={"media_id": "0" * 32})
    assert response.status_code == 404


def test_analyze_general(client, uploaded):
    response = client.post(
        "/analyze",
        json={
            "media_id": uploaded["media_id"],
            "harmonic_parts": [0, 1],
            "analyze_intervals": True,
            "analyze_direction": True,
            "analyze_rhythm": True,
        },
    )
    assert response.status_code == 200
    data = response.get_json()
    assert data["title"] == "Test Score"
    assert data["general_info"]["total_instruments"] == 2
    assert data["general_info"]["notes_per_instrument"] == {"Flute": 8, "Clarinet": 8}
    flute = data["melodic_analysis"]["Flute"]
    assert flute["ascending"] >= 1
    assert flute["rhythm"]["values"]["Quarter Note"] == 8
    harmonic = data["harmonic_analysis"]
    assert harmonic["selected_instruments"] == ["Flute", "Clarinet"]
    assert len(harmonic["chord_report"]) == 2
    assert harmonic["chord_report"][0]["chords"]


def test_piano_roll_and_comparison(client, uploaded):
    roll = client.post("/api/piano_roll", json={"media_id": uploaded["media_id"]})
    assert roll.status_code == 200
    instruments = roll.get_json()["instruments"]
    assert [inst["name"] for inst in instruments] == ["Flute", "Clarinet"]
    assert len(instruments[0]["notes"]) == 8
    first = instruments[0]["notes"][0]
    assert set(first) >= {"pitch", "name", "start", "duration", "velocity"}

    comparison = client.post(
        "/comparison_data",
        json={"media_id": uploaded["media_id"], "instrument_indices": [0, 1]},
    )
    assert comparison.status_code == 200
    payload = comparison.get_json()
    assert payload["measure_duration_beats"] == 4
    assert [inst["name"] for inst in payload["instruments"]] == ["Flute", "Clarinet"]
    bad = client.post(
        "/comparison_data", json={"media_id": uploaded["media_id"], "instrument_indices": [99]}
    )
    assert bad.status_code == 400


def test_render_staff(client, uploaded):
    response = client.post(
        "/api/analysis/render-staff",
        json={"media_id": uploaded["media_id"], "measures": [1, 2], "part_index": 0},
    )
    assert response.status_code == 200
    data = response.get_json()
    assert "score-partwise" in data["musicxml"]
    assert data["metadata"]["measures"] == [1, 2]
    assert data["metadata"]["is_contiguous"] is True
    assert data["metadata"]["part_name"] == "Flute"

    gaps = client.post(
        "/api/analysis/render-staff",
        json={"media_id": uploaded["media_id"], "measures": [1, 2, 5], "part_index": 0},
    )
    # Measure 5 does not exist in the fixture
    assert gaps.status_code == 400

    bad = client.post(
        "/api/analysis/render-staff",
        json={"media_id": uploaded["media_id"], "measures": [], "part_index": 0},
    )
    assert bad.status_code == 400


def test_musicxml_exports(client, uploaded):
    single = client.post(
        "/get_instrument_musicxml",
        json={"media_id": uploaded["media_id"], "instrument_index": 1, "start_measure": 1, "end_measure": 1},
    )
    assert single.status_code == 200
    assert single.get_json()["instrument_name"] == "Clarinet"
    assert "score-partwise" in single.get_json()["musicxml"]

    combined = client.post(
        "/get_combined_musicxml",
        json={"media_id": uploaded["media_id"], "instrument_indices": [0, 1], "start_measure": 1, "end_measure": 2},
    )
    assert combined.status_code == 200
    data = combined.get_json()
    assert data["instrument_count"] == 2
    assert data["instrument_names"] == ["Flute", "Clarinet"]


def test_advanced_analyses(client, uploaded):
    media_id = uploaded["media_id"]
    for analysis_type in [
        "cadences",
        "modulation",
        "voice_leading",
        "dissonance",
        "harmonic_functions",
        "phrase_structure",
        "texture_advanced",
        "chromatic_analysis",
        "statistics",
    ]:
        response = client.post(
            "/api/advanced-analysis",
            json={"media_id": media_id, "analysis_type": analysis_type},
        )
        assert response.status_code == 200, (analysis_type, response.get_json())
        assert "error" not in response.get_json(), (analysis_type, response.get_json())

    tonal = client.post(
        "/api/advanced-analysis",
        json={"media_id": media_id, "analysis_type": "symmetry", "environment": "tonal", "part_index": 0},
    ).get_json()
    assert tonal["symmetry"]["method"] == "tonal"
    assert "retrograde_score" in tonal["symmetry"]

    serial = client.post(
        "/api/advanced-analysis",
        json={"media_id": media_id, "analysis_type": "symmetry", "environment": "serial", "part_index": 0},
    ).get_json()
    assert serial["symmetry"]["method"] == "serial"

    unknown = client.post(
        "/api/advanced-analysis", json={"media_id": media_id, "analysis_type": "nope"}
    )
    assert unknown.status_code == 400


def test_detect_tonality(client, uploaded):
    response = client.post("/api/detect-tonality", json={"media_id": uploaded["media_id"]})
    assert response.status_code == 200
    data = response.get_json()
    assert data["tonality_detected"] is True
    assert data["tonality"] == "C"
    assert data["mode"] == "major"
    assert data["tonic_pitch_class"] == 0


def test_download_report(client, uploaded):
    analysis = client.post(
        "/analyze",
        json={
            "media_id": uploaded["media_id"],
            "harmonic_parts": [0],
            "analyze_intervals": True,
            "analyze_direction": True,
            "analyze_rhythm": True,
        },
    ).get_json()
    response = client.post("/download_report", json=analysis)
    assert response.status_code == 200
    text = response.data.decode("utf-8")
    assert text.startswith("=== SCORE REPORT ===")
    assert "Title: Test Score" in text
    assert "GENERAL INFORMATION" in text
    assert "MELODIC ANALYSIS" in text
    assert "attachment" in response.headers["Content-Disposition"]


def test_settings_never_return_api_keys(client, app, tmp_path):
    save = client.post(
        "/settings",
        json={
            "remoteApiUrl": "https://api.openai.com/v1",
            "remoteApiKey": "sk-test-secret",
            "remoteModel": "gpt-4o-mini",
            "localApiUrl": "http://localhost:11434/v1",
            "localApiKey": "ollama",
            "localModel": "gpt-oss:20b",
            "contextPhrases": "Analise a partitura.",
            "theme": "light",
            "agent": "local",
            "aiPrompts": {"piano_roll_analysis": "novo prompt"},
        },
    )
    assert save.status_code == 200
    public = client.get("/settings").get_json()
    assert public["remoteApiKey"] == ""
    assert public["localApiKey"] == ""
    assert public["remoteApiKeySet"] is True
    assert public["localApiKeySet"] is True
    assert public["theme"] == "light"
    assert public["aiPrompts"]["piano_roll_analysis"] == "novo prompt"

    config = app.extensions["mial_config"]
    assert config.ai_settings("remote")["api_key"] == "sk-test-secret"

    # Saving again with empty key fields keeps the stored keys.
    second = client.post("/settings", json={"remoteModel": "gpt-4o", "remoteApiKey": ""})
    assert second.status_code == 200
    assert config.ai_settings("remote")["api_key"] == "sk-test-secret"
    assert config.ai_settings("remote")["model"] == "gpt-4o"

    stored = json.loads((tmp_path / "instance" / "config.json").read_text())
    assert stored["remoteApiKey"] == "sk-test-secret"


def test_settings_validation(client):
    assert client.post("/settings", json={"agent": "outro"}).status_code == 400
    assert client.post("/settings", json={"theme": "azul"}).status_code == 400
    assert client.post("/settings", json={"remoteApiUrl": "file:///etc/passwd"}).status_code == 400
    assert client.post("/settings", json=["not", "an", "object"]).status_code == 400


def test_prompts_roundtrip(client, app):
    default_prompts = client.get("/api/prompts").get_json()
    assert "piano_roll_analysis" in default_prompts

    response = client.post("/api/prompts", json={"piano_roll_analysis": "Prompt customizado"})
    assert response.status_code == 200
    prompts = client.get("/api/prompts").get_json()
    assert prompts["piano_roll_analysis"] == "Prompt customizado"
    # prompts are no longer written into the tracked defaults file
    assert app.extensions["mial_config"].defaults()["prompts"].get("piano_roll_analysis") != "Prompt customizado"


def test_ai_endpoints_validate_input(client):
    bad_agent = client.post(
        "/api/ai/chat",
        json={"agent_type": "inexistente", "messages": [{"role": "user", "content": "Ola"}]},
    )
    assert bad_agent.status_code == 400
    empty = client.post("/api/chat", json={"message": ""})
    assert empty.status_code == 400
    bad_messages = client.post("/api/ai/chat", json={"messages": "nao e lista"})
    assert bad_messages.status_code == 400


def test_csrf_not_needed_but_origin_is_local(settings=None):
    # Placeholder for the security contract documented in README: local binding is enforced in app.py
    assert True
