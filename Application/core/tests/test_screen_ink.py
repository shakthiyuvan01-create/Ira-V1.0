"""Screen ink: plan parsing, grid mapping, area crops, and an offscreen paint."""
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import screen_ink as ink  # noqa: E402


class PlanTests(unittest.TestCase):
    def test_parses_marks_and_card(self):
        text = json.dumps({
            "say": "Click Settings, then Display.",
            "marks": [
                {"kind": "circle", "box": [100, 200, 150, 260], "label": "1. Settings"},
                {"kind": "arrow", "from": [500, 500], "to": [600, 700], "label": "2. then here"},
                {"kind": "underline", "box": [300, 100, 320, 400]},
                {"kind": "label", "at": [50, 50], "label": "note"},
                {"kind": "dot", "point": [10, 10]},
            ],
            "card": {"title": "Steps", "items": ["Open Settings", "Pick Display"]},
        })
        plan = ink.parse_plan(f"```json\n{text}\n```")
        self.assertEqual(plan.say, "Click Settings, then Display.")
        self.assertEqual([m.kind for m in plan.marks], ["circle", "arrow", "underline", "label", "dot"])
        c = plan.marks[0]
        self.assertEqual((c.x1, c.y1, c.x2, c.y2), (200, 100, 260, 150))  # [ymin,xmin,ymax,xmax] → x/y
        a = plan.marks[1]
        self.assertEqual((a.x1, a.y1, a.x2, a.y2), (500, 500, 700, 600))
        self.assertEqual(plan.card_items, ["Open Settings", "Pick Display"])

    def test_bad_marks_are_dropped_not_guessed(self):
        plan = ink.parse_plan(json.dumps({"marks": [
            {"kind": "circle", "box": [1, 2, 3]},              # wrong length
            {"kind": "box", "box": ["a", 0, 10, 10]},          # not numbers
            {"kind": "explode", "box": [0, 0, 100, 100]},      # unknown kind
            {"kind": "arrow", "from": [10, 10], "to": [11, 11]},  # zero length
            {"kind": "label", "at": [5, 5]},                   # label without text
            {"kind": "box", "box": [-50, 0, 2000, 500], "color": "plaid"},  # clamped
        ]}))
        self.assertEqual(len(plan.marks), 1)
        m = plan.marks[0]
        self.assertEqual((m.y1, m.y2), (0, 1000))
        self.assertEqual(m.color, ink.DEFAULT_COLOR)

    def test_caps_mark_count_and_label_length(self):
        many = [{"kind": "dot", "at": [i * 10, i * 10], "label": "x" * 200} for i in range(30)]
        plan = ink.parse_plan(json.dumps({"marks": many}))
        self.assertEqual(len(plan.marks), ink.MAX_MARKS)
        self.assertLessEqual(len(plan.marks[0].label), ink.MAX_LABEL + 1)

    def test_plain_text_answer_becomes_speech(self):
        plan = ink.parse_plan("It's in the top-right menu.")
        self.assertEqual(plan.marks, [])
        self.assertIn("top-right", plan.say)

    def test_grid_to_pixels(self):
        m = ink.Mark("box", 0, 0, 1000, 500)
        px = m.to_pixels(100, 50, 1920, 1080)
        self.assertEqual((px["x1"], px["y1"], px["x2"], px["y2"]), (100, 50, 2020, 590))

    def test_area_fraction(self):
        self.assertEqual(ink.area_fraction((960, 540, 480, 270), (0, 0, 1920, 1080)), (0.5, 0.5, 0.75, 0.75))
        self.assertIsNone(ink.area_fraction((10, 10, 3, 3), (0, 0, 1920, 1080)))
        f = ink.area_fraction((-100, -100, 400, 400), (0, 0, 1000, 1000))
        self.assertEqual(f[:2], (0.0, 0.0))


@unittest.skipUnless(os.environ.get("QT_QPA_PLATFORM") == "offscreen", "needs QT_QPA_PLATFORM=offscreen")
class OverlayPaintTests(unittest.TestCase):
    def test_overlay_paints_every_kind(self):
        from PyQt6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from core import ink_window
        overlay = ink_window.InkOverlay()
        plan = ink.parse_plan(json.dumps({"marks": [
            {"kind": "circle", "box": [100, 100, 200, 200], "label": "here"},
            {"kind": "box", "box": [300, 300, 400, 500]},
            {"kind": "underline", "box": [600, 100, 620, 400]},
            {"kind": "arrow", "from": [700, 700], "to": [900, 900], "label": "then"},
            {"kind": "dot", "at": [500, 500]},
            {"kind": "label", "at": [50, 900], "label": "note"},
        ], "card": {"title": "Steps", "items": ["one", "two"]}}))
        left, top, w, h = ink_window.primary_rect()
        overlay.present([m.to_pixels(left, top, w, h) for m in plan.marks], plan.card_title, plan.card_items, 5)
        overlay._t0 -= 10  # pretend every stroke has finished drawing
        image = overlay.grab()
        self.assertFalse(image.isNull())
        overlay.wipe()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
