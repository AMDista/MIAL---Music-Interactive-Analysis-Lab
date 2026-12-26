import os
import time

import pytest

from mial.storage import MediaStore, UploadError


class FakeFile:
    def __init__(self, filename, data=b"<score-partwise/>"):
        self.filename = filename
        self.stream = __import__("io").BytesIO(data)


def test_media_store_saves_and_loads(tmp_path):
    store = MediaStore(tmp_path / "uploads")
    meta = store.save_upload(FakeFile("partitura.musicxml"))
    assert store.is_valid_id(meta["media_id"])
    assert store.get_path(meta["media_id"]).is_file()
    assert store.get_meta(meta["media_id"])["original_name"] == "partitura.musicxml"
    assert store.delete(meta["media_id"]) is True
    assert store.get_meta(meta["media_id"]) is None


def test_media_store_rejects_bad_extension_and_empty(tmp_path):
    store = MediaStore(tmp_path / "uploads")
    with pytest.raises(UploadError):
        store.save_upload(FakeFile("notas.txt"))
    with pytest.raises(UploadError):
        store.save_upload(FakeFile("vazio.musicxml", b""))


def test_media_store_size_limit(tmp_path):
    store = MediaStore(tmp_path / "uploads", max_bytes=10)
    with pytest.raises(UploadError) as excinfo:
        store.save_upload(FakeFile("grande.musicxml", b"x" * 11))
    assert excinfo.value.status_code == 413
    assert list((tmp_path / "uploads").iterdir()) == []


def test_media_store_strips_directories(tmp_path):
    store = MediaStore(tmp_path / "uploads")
    meta = store.save_upload(FakeFile("../../etc/passwd.musicxml"))
    assert meta["original_name"] == "passwd.musicxml"
    assert store.get_path(meta["media_id"]).parent.parent == (tmp_path / "uploads").resolve()
    with pytest.raises(UploadError):
        store.get_path("..")
    with pytest.raises(UploadError):
        store.get_path("../" * 5)


def test_cleanup_expired(tmp_path):
    store = MediaStore(tmp_path / "uploads", ttl_seconds=1)
    meta = store.save_upload(FakeFile("antiga.musicxml"))
    meta_path = tmp_path / "uploads" / meta["media_id"] / "meta.json"
    old = time.time() - 3600
    os.utime(meta_path, (old, old))
    source = tmp_path / "uploads" / meta["media_id"] / "source.musicxml"
    os.utime(source, (old, old))
    assert store.cleanup_expired() == 1
    assert store.get_meta(meta["media_id"]) is None
