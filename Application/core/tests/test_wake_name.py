"""Choosing the wake phrase: ready-made models or a custom model file. Offline."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import wake_word  # noqa: E402


class WakeNameTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(wake_word, "_SETTINGS", Path(self.tmp.name) / "wake_word.json")
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_default_is_hey_jarvis(self):
        self.assertEqual(wake_word.selected_model(), "hey_jarvis")
        self.assertEqual(wake_word.wake_name(), "Hey Jarvis")

    def test_pick_a_ready_made_phrase(self):
        ok, _ = wake_word.choose("Hey Mycroft")
        self.assertTrue(ok)
        self.assertEqual(wake_word.selected_model(), "hey_mycroft")
        self.assertEqual(wake_word._model_key("hey_mycroft"), "hey_mycroft")

    def test_custom_model_file(self):
        model = Path(self.tmp.name) / "hey_friday_v0.1.onnx"
        model.write_bytes(b"x")
        ok, msg = wake_word.choose(str(model), "Hey Friday")
        self.assertTrue(ok, msg)
        self.assertEqual(wake_word.selected_model(), str(model))
        self.assertEqual(wake_word.wake_name(), "Hey Friday")
        self.assertEqual(wake_word._model_key(str(model)), "hey_friday")

    def test_unknown_phrase_explains_options(self):
        ok, msg = wake_word.choose("Hey Friday")
        self.assertFalse(ok)
        self.assertIn(".onnx", msg)
        self.assertEqual(wake_word.selected_model(), "hey_jarvis")

    def test_missing_custom_file_falls_back(self):
        wake_word._SETTINGS.write_text('{"model": "C:/nowhere/x.onnx"}', encoding="utf-8")
        self.assertEqual(wake_word.selected_model(), "hey_jarvis")


if __name__ == "__main__":
    unittest.main()
