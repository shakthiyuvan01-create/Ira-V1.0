"""Offline tests for 3D Studio voice commands."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import studio_intents  # noqa: E402


class StudioIntentTests(unittest.TestCase):
    def test_open_phrases(self):
        for text in ("Ira, open 3D studio", "design with Ira", "open the 3d designer"):
            self.assertEqual(studio_intents.match(text), {"action": "open"}, text)
        self.assertTrue(studio_intents.is_open_command("open 3D studio"))
        self.assertFalse(studio_intents.is_open_command("open chrome"))

    def test_design_commands(self):
        cases = {
            "add a red cube": {"action": "add", "type": "cube", "count": 1, "color": "red"},
            "add three spheres": {"action": "add", "type": "sphere", "count": 3},
            "make it blue please": {"action": "material", "target": "it", "color": "blue"},
            "move it up 2": {"action": "transform", "target": "it", "move": "up", "amount": 2.0},
            "rotate the torus 90 degrees on the x axis":
                {"action": "transform", "target": "torus", "rotate": 90.0, "axis": "x"},
            "delete the sphere": {"action": "delete", "target": "sphere"},
            "export as glb": {"action": "export", "format": "glb", "name": ""},
            "undo": {"action": "undo"},
        }
        for text, expected in cases.items():
            self.assertEqual(studio_intents.match(text), expected, text)

    def test_gesture_mode_commands(self):
        on = {"action": "gesture", "on": True}
        off = {"action": "gesture", "on": False}
        cases = {
            "gesture mode on": on, "Ira, turn on gesture mode": on, "start hand control": on,
            "control the studio with my hands": on, "enable hand tracking please": on,
            "gesture mode off": off, "turn off hand control": off, "stop gestures": off,
        }
        for text, expected in cases.items():
            self.assertEqual(studio_intents.match(text), expected, text)
            self.assertEqual(studio_intents.gesture_command(text), expected, text)
        self.assertIsNone(studio_intents.gesture_command("open chrome"))
        self.assertIsNone(studio_intents.gesture_command("hand me the cube"))

    def test_unrelated_speech_is_left_alone(self):
        for text in ("open chrome", "what's the weather", "make me a sandwich"):
            self.assertIsNone(studio_intents.match(text), text)


if __name__ == "__main__":
    unittest.main()
