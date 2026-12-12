"""Pronunciation dictionary, push-to-talk gating and sound-control parsing."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import pronunciation, push_to_talk  # noqa: E402


@pytest.fixture
def words(tmp_path, monkeypatch):
    monkeypatch.setattr(pronunciation, "STORE", tmp_path / "pronunciations.json")
    monkeypatch.setattr(pronunciation, "_cache", None)
    return tmp_path


def test_teach_apply_and_forget(words):
    assert pronunciation.apply("Hello Kedasu") == "Hello Kedasu"
    pronunciation.teach("Kedasu", "keh-DAH-soo")
    assert pronunciation.apply("Hello kedasu, hi KEDASU.") == "Hello keh-DAH-soo, hi keh-DAH-soo."
    assert pronunciation.apply("Kedasuu stays") == "Kedasuu stays"   # whole words only
    assert "Kedasu as keh-DAH-soo" in pronunciation.describe()
    pronunciation.forget("KEDASU")
    assert pronunciation.apply("Hello Kedasu") == "Hello Kedasu"


def test_longest_phrase_wins_and_reteach_replaces(words):
    pronunciation.teach("Delhi", "DEL-ee")
    pronunciation.teach("New Delhi", "nyoo DEL-ee")
    assert pronunciation.apply("New Delhi and Delhi") == "nyoo DEL-ee and DEL-ee"
    pronunciation.teach("delhi", "DELL-hee")
    data = json.loads((words / "pronunciations.json").read_text(encoding="utf-8"))
    assert data == {"delhi": "DELL-hee", "New Delhi": "nyoo DEL-ee"}


def test_teach_needs_both_parts(words):
    assert "Tell me" in pronunciation.teach("", "x")
    assert not (words / "pronunciations.json").exists()


def test_push_to_talk_gates_the_mic(tmp_path, monkeypatch):
    monkeypatch.setattr(push_to_talk, "CONFIG_PATH", tmp_path / "persona_config.json")
    assert push_to_talk.saved_key() == "off"
    (tmp_path / "persona_config.json").write_text(json.dumps({"push_to_talk": "f8"}))
    assert push_to_talk.saved_key() == "f8"

    state = push_to_talk._state
    monkeypatch.setattr(state, "supported", True)
    monkeypatch.setattr(state, "_thread", object())          # no real key watcher
    monkeypatch.setattr(type(state), "_watch", lambda self: None)
    seen = []
    state.listeners.append(seen.append)
    try:
        state.key = "f8"
        assert push_to_talk.is_enabled() and not push_to_talk.mic_allowed()
        state._set_held(True)
        assert push_to_talk.mic_allowed() and seen == [True]
        state._set_held(False)
        assert not push_to_talk.mic_allowed() and seen == [True, False]
        state.key = "off"
        assert push_to_talk.mic_allowed()
    finally:
        state.listeners.remove(seen.append)
        state.key = "off"


def test_unsupported_platform_keeps_mic_open(monkeypatch):
    monkeypatch.setattr(push_to_talk._state, "supported", False)
    monkeypatch.setattr(push_to_talk._state, "key", "ctrl+space")
    assert push_to_talk.mic_allowed()


def test_sound_actions_and_amounts():
    cs = pytest.importorskip("actions.computer_settings")
    assert cs._as_int("by 30%") == 30 and cs._as_int(12.6) == 13 and cs._as_int("loud") is None
    assert cs.ACTION_MAP["unmute"] is cs.volume_unmute
    assert cs.ACTION_MAP["toggle_mute"] is cs.volume_toggle_mute
    assert cs._detect_action("next song")["action"] == "next_track"
    assert cs._detect_action("sound on")["action"] == "unmute"


def test_video_time_parsing_and_local_files(tmp_path):
    vp = pytest.importorskip("actions.video_player")
    assert vp._seconds("1:20") == 80 and vp._seconds("2 minutes") == 120
    assert vp._seconds("1m30s") == 90 and vp._seconds("soon") is None
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"\0")
    assert vp._as_local_file(str(clip)) == clip
    assert vp._as_local_file(str(tmp_path / "missing.mp4")) is None
    assert "No video" in vp.video_player({"action": "pause"})
