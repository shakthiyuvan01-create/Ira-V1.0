"""Offline tests for features ported from Brahma Sol."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import learned_rules  # noqa: E402


class LearnedRulesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(learned_rules, "RULES_FILE", Path(self.tmp.name) / "rules.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_explicit_phrases_are_learned(self):
        rule = learned_rules.learn_from_utterance("From now on, reply in short sentences.")
        self.assertEqual(rule["rule"], "Reply in short sentences")
        self.assertIn("Reply in short sentences", learned_rules.prompt_section())

    def test_questions_and_ordinary_requests_are_not_learned(self):
        for text in ("what time is it?", "always?", "open chrome",
                     "never mind that, open chrome instead",
                     "don't change my wallpaper, tell me about it"):
            self.assertIsNone(learned_rules.learn_from_utterance(text), text)

    def test_duplicates_and_delete(self):
        first = learned_rules.add_rule("never open edge")
        again = learned_rules.add_rule("Never open Edge")
        self.assertEqual(first["rule"]["id"], again["rule"]["id"])
        self.assertTrue(learned_rules.delete_rule(first["rule"]["id"])["ok"])
        self.assertEqual(learned_rules.prompt_section(), "")


class ToolDeclarationTests(unittest.TestCase):
    def test_new_tools_have_valid_declarations(self):
        from actions.globe_view import TOOL as globe
        from actions.live_info import TOOL as live
        from core.workspace_snapshots import TOOL as snap
        for tool in (globe, live, snap, learned_rules.TOOL):
            self.assertRegex(tool["name"], r"^[a-z_]+$")
            self.assertEqual(tool["parameters"]["type"], "OBJECT")
            self.assertTrue(callable(tool["handler"]))


if __name__ == "__main__":
    unittest.main()
