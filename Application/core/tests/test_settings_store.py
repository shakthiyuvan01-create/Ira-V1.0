"""Settings store: provider keys/models, Gemini backup-key rotation, UI prefs."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import settings_store as ss  # noqa: E402


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(ss, "API_FILE", tmp_path / "api_keys.json")
    monkeypatch.setattr(ss, "UI_FILE", tmp_path / "ui_settings.json")
    monkeypatch.setattr(ss, "ENV_FILE", tmp_path / ".env")
    for var in ("GEMINI_API_KEY", "GEMINI_MODEL", "XKIRO_API_KEY",
                "XKIRO_MODEL", "AI_PROVIDER_ORDER"):
        monkeypatch.delenv(var, raising=False)
    return tmp_path


def test_save_and_load_gemini_and_xkiro(store):
    r = ss.save_providers({
        "gemini_api_key": "AIzaPRIMARY", "gemini_model": "gemini-2.5-pro",
        "gemini_backup_keys": ["AIzaB1", " ", "AIzaB1", "AIzaPRIMARY", "AIzaB2"],
        "xkiro_api_key": "xk-1", "xkiro_model": "cohere/command-a",
    })
    assert not r["errors"]
    p = ss.load_providers()
    assert p["gemini_api_key"] == "AIzaPRIMARY"
    assert p["gemini_model"] == "gemini-2.5-pro"
    # blanks, duplicates and the primary key are dropped from backups
    assert p["gemini_backup_keys"] == ["AIzaB1", "AIzaB2"]
    assert p["xkiro_api_key"] == "xk-1" and os.environ["XKIRO_MODEL"] == "cohere/command-a"
    assert "XKIRO_API_KEY=" in (store / ".env").read_text()


def test_blank_fields_leave_values_unchanged(store):
    ss.save_providers({"gemini_api_key": "AIzaKEEP", "xkiro_api_key": "xk-keep"})
    ss.save_providers({"gemini_api_key": "", "xkiro_api_key": ""})
    assert ss.load_providers()["gemini_api_key"] == "AIzaKEEP"
    assert os.environ["XKIRO_API_KEY"] == "xk-keep"


def test_rotate_gemini_key_cycles_through_backups(store):
    ss.save_providers({"gemini_api_key": "K1", "gemini_backup_keys": ["K2", "K3"]})
    assert ss.rotate_gemini_key() == "K2"
    assert ss.rotate_gemini_key() == "K3"
    assert ss.rotate_gemini_key() == "K1"
    # the saved primary key never changes
    assert json.loads((store / "api_keys.json").read_text())["gemini_api_key"] == "K1"


def test_rotate_without_backups_does_nothing(store):
    ss.save_providers({"gemini_api_key": "ONLY"})
    assert ss.rotate_gemini_key() == ""
    assert os.environ["GEMINI_API_KEY"] == "ONLY"


def test_provider_mode_writes_order(store):
    assert ss.provider_mode() == "cloud"
    ss.save_providers({"provider_mode": "local"})
    assert os.environ["AI_PROVIDER_ORDER"].startswith("ollama")
    assert ss.provider_mode() == "local"


def test_custom_order_kept_when_mode_unchanged(store, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER_ORDER", "gemini,xkiro")
    ss.save_providers({"provider_mode": "cloud"})
    assert os.environ["AI_PROVIDER_ORDER"] == "gemini,xkiro"


def test_voice_engine_saved_to_api_keys(store):
    ss.save_providers({"tts_engine": "kokoro", "gemini_tts_first_audio_seconds": 1.5})
    cfg = json.loads((store / "api_keys.json").read_text())
    assert cfg["tts_engine"] == "kokoro" and cfg["gemini_tts_first_audio_seconds"] == 1.5


def test_ui_prefs_defaults_validation_and_roundtrip(store):
    assert ss.load_ui_prefs() == ss.UI_DEFAULTS
    r = ss.save_ui_prefs({"accent": "#8B5CF6", "hud_quality": "low",
                          "hud_fps": "smooth", "ambient_glow": False})
    assert set(r["saved"]) == {"accent", "hud_quality", "hud_fps", "ambient_glow"}
    prefs = ss.load_ui_prefs()
    assert prefs["accent"] == "#8B5CF6" and prefs["hud_quality"] == "low"
    assert prefs["ambient_glow"] is False
    bad = ss.save_ui_prefs({"accent2": "green"})
    assert bad["errors"] and ss.load_ui_prefs()["accent2"] == "#00FF88"


def test_corrupt_ui_prefs_fall_back_to_defaults(store):
    (store / "ui_settings.json").write_text('{"accent": "nope", "hud_fps": "warp"}')
    prefs = ss.load_ui_prefs()
    assert prefs["accent"] == "#00AFFF" and prefs["hud_fps"] == "balanced"


def test_key_tests_reject_blank_and_spaces():
    assert ss.test_gemini_key("")[0] is False
    assert ss.test_gemini_key("AIza bad key")[0] is False
    assert ss.test_xkiro_key("")[0] is False
