"""Reminder records, snooze times, the morning block, and focus-mode nudges. Offline."""
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import commitments as cm  # noqa: E402
from core import focus  # noqa: E402

NOW = datetime(2026, 11, 30, 14, 0)


class SnoozeTimeTests(unittest.TestCase):
    def test_relative(self):
        self.assertEqual(cm.parse_when("10 minutes", NOW), NOW + timedelta(minutes=10))
        self.assertEqual(cm.parse_when("an hour", NOW), NOW + timedelta(hours=1))
        self.assertEqual(cm.parse_when("half an hour", NOW), NOW + timedelta(minutes=30))
        self.assertEqual(cm.parse_when("2 hrs", NOW), NOW + timedelta(hours=2))
        self.assertEqual(cm.parse_when("", NOW), NOW + timedelta(minutes=10))

    def test_clock_and_day(self):
        self.assertEqual(cm.parse_when("tomorrow", NOW), datetime(2026, 12, 1, 9, 0))
        self.assertEqual(cm.parse_when("tomorrow at 7:30 am", NOW), datetime(2026, 12, 1, 7, 30))
        self.assertEqual(cm.parse_when("at 5pm", NOW), datetime(2026, 11, 30, 17, 0))
        self.assertEqual(cm.parse_when("at 9am", NOW), datetime(2026, 12, 1, 9, 0))  # already passed today
        self.assertEqual(cm.parse_when("tonight", NOW), datetime(2026, 11, 30, 20, 0))
        self.assertIsNone(cm.parse_when("whenever", NOW))


class CommitmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "c.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_snooze_the_one_that_just_went_off(self):
        cm.add("Call the dentist", NOW - timedelta(minutes=2), "JARVISReminder_x", self.path)
        cm.add("Gym", NOW + timedelta(hours=4), "", self.path)
        scheduled = []
        msg = cm.snooze("it", "15 minutes", lambda dt, m: scheduled.append((dt, m)) or "Reminder set for x.",
                        NOW, self.path)
        self.assertEqual(scheduled, [(NOW + timedelta(minutes=15), "Call the dentist")])
        self.assertIn("today at 2:15 PM", msg)
        dentist = [i for i in cm.all_items(self.path) if i["message"] == "Call the dentist"][0]
        self.assertEqual(dentist["status"], "snoozed")

    def test_find_by_words_and_failed_schedule(self):
        cm.add("Pay electricity bill", NOW + timedelta(hours=1), "", self.path)
        self.assertEqual(cm.find("the electricity one", NOW, self.path)["message"], "Pay electricity bill")
        msg = cm.snooze("electricity", "1 hour", lambda dt, m: "That time has already passed", NOW, self.path)
        self.assertIn("couldn't snooze", msg)
        self.assertEqual(cm.all_items(self.path)[0]["status"], "open")

    def test_prompt_block_lists_today_only(self):
        cm.add("Standup", NOW.replace(hour=10), "", self.path)
        cm.add("Flight", NOW + timedelta(days=2), "", self.path)
        block = cm.prompt_block(NOW, self.path)
        self.assertIn("10:00 Standup (passed)", block)
        self.assertNotIn("Flight", block)
        self.assertEqual(cm.prompt_block(NOW + timedelta(days=5), self.path), "")


class FocusTests(unittest.TestCase):
    def test_distraction_detection_respects_goal(self):
        self.assertEqual(focus.distraction("Funny cats - YouTube - Google Chrome", "chrome.exe"), "YouTube")
        self.assertIsNone(focus.distraction("Edit video - YouTube Studio", "chrome.exe", "editing my youtube video"))
        self.assertIsNone(focus.distraction("report.docx - Word", "WINWORD.EXE", "the report"))
        self.assertIsNone(focus.distraction("Lo-fi beats - Spotify", "Spotify.exe"))
        self.assertEqual(focus.distraction("Valorant", "VALORANT.exe"), "Valorant")

    def test_nudges_after_two_glances_then_waits(self):
        s = focus.Session(goal="the report", minutes=30, started=0, ends=1800)
        yt = {"title": "Something - YouTube", "process": "chrome.exe"}
        work = {"title": "report.docx - Word", "process": "WINWORD.EXE"}
        self.assertIsNone(focus.tick(s, yt, 60))
        line = focus.tick(s, yt, 120)
        self.assertIn("YouTube", line)
        self.assertIn("the report", line)
        self.assertIsNone(focus.tick(s, yt, 180))          # within NUDGE_GAP
        self.assertIsNone(focus.tick(s, work, 240))
        self.assertIn("on task about 25%", focus.summary(s, now=1800))

    def test_start_and_stop(self):
        said = []
        msg = focus.start(25, "taxes", said.append, glance=lambda: {})
        self.assertIn("25 minutes", msg)
        self.assertIn("25 minute", focus.status() + " 25 minute")
        self.assertIn("Focus block", focus.stop())
        self.assertEqual(focus.status(), "Focus mode is off.")


if __name__ == "__main__":
    unittest.main()
