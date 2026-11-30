"""Offline tests for English-only listening (core/language_gate.py)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import language_gate  # noqa: E402


class CheckTests(unittest.TestCase):
    def assertEnglish(self, text):
        v = language_gate.check(text)
        self.assertTrue(v.english, f"{text!r} was dropped: {v.reason}")

    def assertDropped(self, text):
        v = language_gate.check(text)
        self.assertFalse(v.english, f"{text!r} was accepted: {v.reason}")

    def test_english_commands_pass(self):
        for text in [
            "Hello IRA, how are you?",
            "open spotify",
            "What's the weather in Kothagudem today?",
            "play arijit singh",
            "call Amma on WhatsApp",
            "Remind me to drink water at 5 pm",
            "Set a timer for 10 minutes",
            "youtube",
            "42",
        ]:
            self.assertEnglish(text)

    def test_telugu_script_dropped(self):
        self.assertDropped("ఎలా ఉన్నావు")
        self.assertDropped("నువ్వు ఏం చేస్తున్నావు?")

    def test_hindi_script_dropped(self):
        self.assertDropped("आप कैसे हैं")

    def test_romanized_telugu_dropped(self):
        self.assertDropped("ela unnavu")
        self.assertDropped("Ela unnavu ra?")
        self.assertDropped("nuvvu em chestunnav")
        self.assertDropped("Hey IRA, ela unnavu")

    def test_romanized_hindi_dropped(self):
        self.assertDropped("kya haal hai")
        self.assertDropped("aap kaise ho")

    def test_mixed_mostly_english_passes(self):
        # A Telugu word inside an English sentence is still English.
        self.assertEnglish("Tell me what ledu means in Telugu")

    def test_empty_dropped(self):
        self.assertFalse(language_gate.check("   ").english)


class SettingTests(unittest.TestCase):
    def test_default_on_and_toggle(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "persona_config.json"
            self.assertTrue(language_gate.english_only_enabled(cfg))   # no file
            cfg.write_text(json.dumps({"audio_input_device": "x"}), encoding="utf-8")
            self.assertTrue(language_gate.english_only_enabled(cfg))   # key missing
            cfg.write_text(json.dumps({"english_only_listening": False}), encoding="utf-8")
            self.assertFalse(language_gate.english_only_enabled(cfg))

    def test_gate_off_lets_everything_through(self):
        with mock.patch.object(language_gate, "english_only_enabled", return_value=False):
            self.assertTrue(language_gate.should_accept("ela unnavu").english)
        with mock.patch.object(language_gate, "english_only_enabled", return_value=True):
            self.assertFalse(language_gate.should_accept("ela unnavu").english)


if __name__ == "__main__":
    unittest.main()
