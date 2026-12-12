"""Offline tests for the install-time Kokoro voice download (no network, no torch)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

huggingface_hub = pytest.importorskip("huggingface_hub")

from core import kokoro_setup as ks  # noqa: E402


@pytest.fixture()
def fake_hub(tmp_path, monkeypatch):
    """A fake Hugging Face cache: hf_hub_download writes a partial blob, then 'caches' the file."""
    blobs = tmp_path / "blobs"
    blobs.mkdir()
    cached: set = set()
    calls: list = []
    sizes = {"config.json": 2_000, "kokoro-v1_0.pth": 300_000, "voices/af_heart.pt": 50_000}

    def fake_download(repo_id, filename, **_):
        assert repo_id == ks.REPO_ID
        calls.append(filename)
        (blobs / "x.incomplete").write_bytes(b"0" * (sizes[filename] // 2))
        (blobs / "x.incomplete").unlink()
        cached.add(filename)
        return str(tmp_path / filename)

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fake_download)
    monkeypatch.setattr(ks, "_cached", lambda f: f in cached)
    monkeypatch.setattr(ks, "_file_size", lambda f: sizes.get(f, 0))
    monkeypatch.setattr(ks, "_blobs_dir", lambda: blobs)
    monkeypatch.setattr(ks, "kokoro_installed", lambda: True)
    monkeypatch.setattr(ks, "spacy_ready", lambda: True)
    return {"cached": cached, "calls": calls, "sizes": sizes}


def test_needed_files_always_include_default_voice_and_reject_bad_names():
    files = ks.needed_files(["bf_emma", "../evil", "AF_HEART"])
    assert files == ["config.json", "kokoro-v1_0.pth", "voices/af_heart.pt", "voices/bf_emma.pt"]


def test_download_fetches_missing_files_and_reports_progress(fake_hub):
    seen = []
    assert ks.download(seen.append) is True
    assert fake_hub["calls"] == ["config.json", "kokoro-v1_0.pth", "voices/af_heart.pt"]
    total = sum(fake_hub["sizes"].values())
    sized = [p for p in seen if p.total_bytes]
    assert sized and all(p.total_bytes == total for p in sized)
    assert any(p.fraction == 1.0 for p in sized)
    assert ks.is_ready()


def test_download_skips_files_already_cached(fake_hub):
    fake_hub["cached"].update(ks.needed_files())
    assert ks.download() is True
    assert fake_hub["calls"] == []


def test_download_retries_then_fails_cleanly(fake_hub, monkeypatch):
    monkeypatch.setattr(ks.time, "sleep", lambda s: None)
    attempts = []

    def flaky(repo_id, filename, **_):
        attempts.append(filename)
        raise OSError("connection reset")

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", flaky)
    seen = []
    assert ks.download(seen.append, retries=2) is False
    assert attempts == ["config.json", "config.json"]
    assert "failed" in seen[-1].stage


def test_download_without_kokoro_package_says_why(monkeypatch):
    monkeypatch.setattr(ks, "kokoro_installed", lambda: False)
    seen = []
    assert ks.download(seen.append) is False
    assert "Python 3.10 to 3.12" in seen[-1].stage


def test_cli_check_reports_missing(fake_hub, capsys):
    assert ks.main(["--check"]) == 1
    assert "kokoro-v1_0.pth" in capsys.readouterr().out
    fake_hub["cached"].update(ks.needed_files())
    assert ks.main(["--check"]) == 0


def test_cli_downloads_with_progress_bar(fake_hub, capsys):
    assert ks.main(["--no-verify"]) == 0
    out = capsys.readouterr().out
    assert "ready" in out


def test_cached_reads_a_real_hugging_face_cache_layout(tmp_path, monkeypatch):
    from huggingface_hub import constants
    repo = tmp_path / ("models--" + ks.REPO_ID.replace("/", "--"))
    (repo / "refs").mkdir(parents=True)
    (repo / "refs" / "main").write_text("abc123")
    snap = repo / "snapshots" / "abc123"
    (snap / "voices").mkdir(parents=True)
    (snap / "config.json").write_text("{}")
    (snap / "voices" / "af_heart.pt").write_bytes(b"x")
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path))
    assert ks._cached("config.json")
    assert ks._cached("voices/af_heart.pt")
    assert ks.missing_files() == ["kokoro-v1_0.pth"]
    assert ks._blobs_dir() == repo / "blobs"
