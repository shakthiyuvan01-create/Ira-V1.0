"""Offline tests for first-run onboarding (no Qt, no network)."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import onboarding as ob  # noqa: E402
from core import user_profile as up  # noqa: E402


@pytest.fixture()
def sandbox(tmp_path, monkeypatch):
    persona = tmp_path / "persona"
    monkeypatch.setattr(up, "PERSONA_DIR", persona)
    monkeypatch.setattr(up, "PROFILE_PATH", persona / "user_profile.json")
    monkeypatch.setattr(up, "BACKUP_PATH", persona / "user_profile.backup.json")
    monkeypatch.setattr(ob, "API_FILE", tmp_path / "config" / "api_keys.json")
    monkeypatch.setattr(ob, "ENV_FILE", tmp_path / ".env")
    for k in ("GEMINI_API_KEY", "XKIRO_API_KEY", "GROQ_API_KEY", "HOME_CITY",
              "IRA_SKIP_ONBOARDING"):
        monkeypatch.delenv(k, raising=False)
    up._load_cached.cache_clear()
    yield tmp_path
    up._load_cached.cache_clear()


def test_fresh_install_needs_onboarding(sandbox):
    assert ob.needs_onboarding()
    assert up.address_name() == "Friend"


def test_existing_profile_skips_onboarding(sandbox):
    up.save_profile({"name": "Yuvan", "address_as": "Yuvan"})
    assert not ob.needs_onboarding()


def test_full_flow_writes_profile_keys_and_env(sandbox):
    saved = ob.save_keys("AIza" + "x" * 35, "xk-test", "gsk_test", "groq")
    assert saved == ["Gemini", "Xkiro", "Groq (fast screen vision)"]
    cfg = json.loads(ob.API_FILE.read_text())
    assert cfg["gemini_api_key"].startswith("AIza") and cfg["os_system"]
    env = ob.ENV_FILE.read_text()
    assert "XKIRO_API_KEY=xk-test" in env and "GROQ_API_KEY=gsk_test" in env

    profile = ob.build_profile("Ravi Kumar", city="Hyderabad", country="India",
                               hobbies="cricket, guitar", news_interests=["AI", "Cricket"],
                               personality="conversational")
    ob.finish(profile)
    assert not ob.needs_onboarding()
    assert up.address_name() == "Ravi"
    assert up.hobbies() == ["cricket", "guitar"]
    block = up.prompt_block()
    assert "Ravi" in block and "Hyderabad" in block and "AI, Cricket" in block
    assert "conversational" in block
    assert "HOME_CITY=Hyderabad" in ob.ENV_FILE.read_text()
    assert "Ravi" in up.greeting()


def test_blank_key_never_wipes_existing(sandbox):
    ob.save_keys("AIza" + "y" * 35, "", "")
    ob.save_keys("", "", "")
    assert json.loads(ob.API_FILE.read_text())["gemini_api_key"].startswith("AIzay")


def test_env_upsert_replaces_not_duplicates(sandbox):
    ob.ENV_FILE.write_text("# c\nXKIRO_API_KEY=old\nOTHER=1\n")
    ob.save_keys("", "new", "")
    text = ob.ENV_FILE.read_text()
    assert text.count("XKIRO_API_KEY=") == 1 and "XKIRO_API_KEY=new" in text
    assert "OTHER=1" in text and "# c" in text


def test_validate_keys_warns_but_allows_skip(sandbox):
    assert ob.validate_keys("AIza" + "z" * 35, "k", "") == []
    warn = ob.validate_keys("", "", "")
    assert any("Gemini" in w for w in warn) and any("Ollama" in w for w in warn)
    assert any("doesn't look right" in w for w in ob.validate_keys("bad", "k", ""))


def test_name_required(sandbox):
    with pytest.raises(ValueError):
        ob.build_profile("  ")


def test_reset_keeps_backup_and_prefills(sandbox):
    up.save_profile({"name": "Yuvan", "hobbies": ["Developing AIs"]})
    backup = up.reset_profile()
    assert backup and backup.exists()
    assert ob.needs_onboarding()
    assert up.previous_profile()["name"] == "Yuvan"


def test_personalize(sandbox):
    up.save_profile({"name": "Ravi"})
    assert up.personalize("Done, Yuvan.") == "Done, Ravi."
    decl = [{"description": "Use when Yuvan asks", "parameters": {"x": {"description": "Yuvan's"}}}]
    up.personalize_in_place(decl)
    assert decl[0]["description"] == "Use when Ravi asks"
    assert decl[0]["parameters"]["x"]["description"] == "Ravi's"
    up.save_profile({"name": "Yuvan"})
    assert up.personalize("Done, Yuvan.") == "Done, Yuvan."


def test_owner_profile_without_new_fields_still_works(sandbox):
    up.save_profile({"name": "Yuvan", "address_as": "Yuvan",
                     "location": {"city": "Kothagudem", "state": "Telangana", "country": "India"},
                     "hobbies": ["Developing AIs", "Improving IRA"]})
    block = up.prompt_block()
    assert "Kothagudem, Telangana, India" in block
    assert "IRA's own developer" in block
    assert up.personality() == "smart"


def test_skip_env(sandbox, monkeypatch):
    monkeypatch.setenv("IRA_SKIP_ONBOARDING", "1")
    assert not ob.needs_onboarding()


def test_ollama_status_never_raises(sandbox, monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")
    s = ob.ollama_status(timeout=0.3)
    assert s["running"] is False and s["model"]
