import io
import os
import tempfile
from pathlib import Path

import pytest
from music21 import clef, key, metadata, meter, note, stream

from mial import create_app


def build_score(parts: dict[str, list[str]], title: str = "Test Score", key_signature: int = 0) -> bytes:
    """Build a 4/4 MusicXML score from {part name: [note names]} with one note per beat."""
    score = stream.Score()
    md = metadata.Metadata()
    md.title = title
    score.metadata = md

    for part_name, pitches in parts.items():
        part = stream.Part()
        part.partName = part_name
        part.insert(0, clef.TrebleClef())
        part.insert(0, key.KeySignature(key_signature))
        part.insert(0, meter.TimeSignature("4/4"))
        measure_no = 1
        beat = 0
        measure = stream.Measure(number=measure_no)
        part.append(measure)
        for pitch_name in pitches:
            if beat >= 4:
                measure_no += 1
                beat = 0
                measure = stream.Measure(number=measure_no)
                part.append(measure)
            measure.append(note.Note(pitch_name, quarterLength=1.0))
            beat += 1
        while beat < 4:
            measure.append(note.Rest(quarterLength=1.0))
            beat += 1
        score.append(part)

    with tempfile.NamedTemporaryFile(suffix=".musicxml", delete=False) as tmp:
        path = tmp.name
    try:
        score.write("musicxml", fp=path)
        return Path(path).read_bytes()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def upload_score(client, content: bytes, filename: str = "score.musicxml") -> dict:
    response = client.post(
        "/upload",
        data={"file": (io.BytesIO(content), filename)},
        content_type="multipart/form-data",
    )
    assert response.status_code == 200, response.get_json()
    return response.get_json()


@pytest.fixture
def app(tmp_path):
    return create_app(instance_dir=tmp_path / "instance", testing=True)


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def simple_score_bytes():
    return build_score({
        "Flute": ["C4", "D4", "E4", "F4", "G4", "A4", "B4", "C5"],
        "Clarinet": ["C4", "E4", "G4", "C5", "G4", "E4", "C4", "C4"],
    })


@pytest.fixture
def uploaded(client, simple_score_bytes):
    return upload_score(client, simple_score_bytes)
