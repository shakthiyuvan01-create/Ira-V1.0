"""Offline tests for mouse control: voice parsing and the safety switch.

The real mouse is never touched: a fake backend records every call.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import mouse_control, mouse_intents  # noqa: E402


class FailSafeException(Exception):
    """Same name as PyAutoGUI's, which is how mouse_control recognises it."""


class FakeMouse:
    def __init__(self, width=1920, height=1080):
        self.width, self.height = width, height
        self.x, self.y = 500, 400
        self.calls = []
        self.fail_next = None

    def _log(self, *call):
        if self.fail_next:
            exc, self.fail_next = self.fail_next, None
            raise exc
        self.calls.append(call)

    def size(self):
        return self.width, self.height

    def position(self):
        return self.x, self.y

    def moveTo(self, x, y, duration=0.0):
        self._log("moveTo", x, y)
        self.x, self.y = x, y

    def click(self, button="left", clicks=1, interval=0.0):
        self._log("click", button, clicks)

    def scroll(self, units):
        self._log("scroll", units)

    def hscroll(self, units):
        self._log("hscroll", units)

    def keyDown(self, key):
        self._log("keyDown", key)

    def keyUp(self, key):
        self._log("keyUp", key)

    def dragTo(self, x, y, duration=0.0, button="left"):
        self._log("dragTo", x, y, button)
        self.x, self.y = x, y

    def mouseDown(self, button="left"):
        self._log("mouseDown", button)

    def mouseUp(self, button="left"):
        self._log("mouseUp", button)


class _Base(unittest.TestCase):
    def setUp(self):
        self.mouse = FakeMouse()
        mouse_control.set_backend(self.mouse)
        mouse_control.set_enabled(False)
        # Act like a single 1920x1080 monitor on any OS.
        self._patches = [
            mock.patch.object(mouse_control, "_is_windows", return_value=False),
            mock.patch.object(mouse_control, "virtual_bounds", return_value=(0, 0, 1920, 1080)),
            mock.patch.object(mouse_control, "monitor_at", return_value=(0, 0, 1920, 1080)),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        mouse_control.set_enabled(False)
        for p in self._patches:
            p.stop()
        mouse_control.set_backend(None)


class MouseIntentParsingTests(unittest.TestCase):
    def test_commands(self):
        cases = {
            "Ira, enable mouse control": {"action": "toggle", "on": True},
            "mouse control off": {"action": "toggle", "on": False},
            "move the mouse to the center": {"action": "move", "position": "center"},
            "move cursor to top left corner of the screen": {"action": "move", "position": "top left"},
            "move mouse to 800, 450": {"action": "move", "x": 800, "y": 450},
            "move mouse to -1200 300": {"action": "move", "x": -1200, "y": 300},
            "move the mouse left 200 pixels": {"action": "move_by", "dx": -200, "dy": 0},
            "nudge the cursor up a bit": {"action": "move_by", "dx": 0, "dy": -40},
            "click": {"action": "click", "button": "left", "clicks": 1},
            "right click": {"action": "click", "button": "right", "clicks": 1},
            "double-click": {"action": "click", "button": "left", "clicks": 2},
            "click the right mouse button": {"action": "click", "button": "right", "clicks": 1},
            "click the center": {"action": "click", "button": "left", "clicks": 1, "position": "center"},
            "scroll down": {"action": "scroll", "direction": "down", "amount": 3},
            "scroll up 10": {"action": "scroll", "direction": "up", "amount": 10},
            "drag to the center": {"action": "drag", "to": {"position": "center"}},
            "drag from top left to 900 500":
                {"action": "drag", "from": {"position": "top left"}, "to": {"x": 900, "y": 500}},
            "start dragging": {"action": "hold"},
            "drop it": {"action": "release"},
            "where is the mouse": {"action": "where"},
        }
        for text, expected in cases.items():
            self.assertEqual(mouse_intents.match(text), expected, text)

    def test_unrelated_text_is_ignored(self):
        for text in ("open chrome", "click the search button", "what's the weather", ""):
            self.assertIsNone(mouse_intents.match(text), text)


class SafetySwitchTests(_Base):
    def test_off_by_default_and_refuses(self):
        self.assertFalse(mouse_control.is_enabled())
        for text in ("click", "move the mouse to the center", "scroll down", "drag to 10 10"):
            reply = mouse_intents.handle(mouse_intents.match(text))
            self.assertIn("Computer control is off", reply, text)
        self.assertEqual(self.mouse.calls, [])

    def test_voice_cannot_switch_on_but_can_switch_off(self):
        reply = mouse_intents.handle(mouse_intents.match("enable mouse control"))
        self.assertIn("only be switched on at your PC", reply)
        self.assertFalse(mouse_control.is_enabled())

        seen = []
        mouse_control.add_listener(seen.append)
        try:
            mouse_control.toggle()          # the UI button / Ctrl+Shift+M
            self.assertTrue(mouse_control.is_enabled())
            mouse_intents.handle(mouse_intents.match("turn off mouse control"))
            self.assertFalse(mouse_control.is_enabled())
        finally:
            mouse_control.remove_listener(seen.append)
        self.assertEqual(seen, [True, False])

    def test_turning_off_releases_a_held_button(self):
        mouse_control.set_enabled(True)
        mouse_control.hold()
        self.assertTrue(mouse_control.is_holding())
        mouse_control.set_enabled(False)
        self.assertFalse(mouse_control.is_holding())
        self.assertEqual(self.mouse.calls[-1], ("mouseUp", "left"))

    def test_failsafe_turns_mouse_control_off(self):
        mouse_control.set_enabled(True)
        self.mouse.fail_next = FailSafeException("corner")
        reply = mouse_intents.handle({"action": "click", "button": "left", "clicks": 1})
        self.assertIn("Failsafe", reply)
        self.assertFalse(mouse_control.is_enabled())


class MouseActionTests(_Base):
    def setUp(self):
        super().setUp()
        mouse_control.set_enabled(True)

    def run_text(self, text):
        return mouse_intents.handle(mouse_intents.match(text))

    def test_named_positions_stay_off_failsafe_corners(self):
        self.run_text("move the mouse to the center")
        self.assertEqual(self.mouse.calls[-1], ("moveTo", 960, 540))
        self.run_text("move the mouse to the top left")
        self.assertEqual(self.mouse.calls[-1], ("moveTo", 12, 12))
        self.run_text("move the mouse to the bottom right")
        self.assertEqual(self.mouse.calls[-1], ("moveTo", 1907, 1067))

    def test_coordinates_are_clamped_to_the_desktop(self):
        self.run_text("move mouse to 5000 -20")
        self.assertEqual(self.mouse.calls[-1], ("moveTo", 1919, 0))

    def test_second_monitor_coordinates(self):
        with mock.patch.object(mouse_control, "virtual_bounds", return_value=(-1920, 0, 1920, 1080)), \
             mock.patch.object(mouse_control, "monitor_at", return_value=(-1920, 0, 0, 1080)):
            self.run_text("move mouse to -1200 300")
            self.assertEqual(self.mouse.calls[-1], ("moveTo", -1200, 300))
            self.run_text("move the mouse to the center")
            self.assertEqual(self.mouse.calls[-1], ("moveTo", -960, 540))

    def test_relative_move(self):
        self.run_text("move the mouse right 100")
        self.assertEqual(self.mouse.calls[-1], ("moveTo", 600, 400))

    def test_clicks(self):
        self.run_text("right click")
        self.assertEqual(self.mouse.calls[-1], ("click", "right", 1))
        self.run_text("double click")
        self.assertEqual(self.mouse.calls[-1], ("click", "left", 2))
        self.run_text("click the center")
        self.assertEqual(self.mouse.calls[-2:], [("moveTo", 960, 540), ("click", "left", 1)])

    def test_scroll_uses_whole_notches_on_windows(self):
        self.run_text("scroll down 2")
        self.assertEqual(self.mouse.calls[-1], ("scroll", -2))
        with mock.patch.object(mouse_control, "_is_windows", return_value=True):
            self.run_text("scroll down 2")
            self.assertEqual(self.mouse.calls[-1], ("scroll", -240))
            self.run_text("scroll right")
            self.assertEqual(self.mouse.calls[-3:],
                             [("keyDown", "shift"), ("scroll", -360), ("keyUp", "shift")])

    def test_drag(self):
        self.run_text("drag from 100 100 to 300 200")
        self.assertEqual(self.mouse.calls[-2:], [("moveTo", 100, 100), ("dragTo", 300, 200, "left")])

    def test_spoken_drag(self):
        self.run_text("start dragging")
        self.run_text("move the mouse to 700 300")
        self.run_text("drop")
        self.assertEqual(self.mouse.calls[-3:],
                         [("mouseDown", "left"), ("moveTo", 700, 300), ("mouseUp", "left")])


class ComputerControlGateTests(_Base):
    def test_llm_mouse_actions_are_gated(self):
        from actions import computer_control as cc
        reply = cc.computer_control({"action": "click", "x": 1, "y": 1})
        self.assertIn("Computer control is off", reply)
        self.assertEqual(self.mouse.calls, [])


if __name__ == "__main__":
    unittest.main()
