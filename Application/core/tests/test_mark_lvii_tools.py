"""Offline checks for the tools built on Mark-LVII modules (no clicks or keys are sent)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


class MarkToolTests(unittest.TestCase):
    def test_declarations(self):
        from actions.app_control import TOOL as app
        from actions.project_check import TOOL as proj
        from actions.screen_agent import TOOL as screen
        for tool in (app, proj, screen):
            self.assertEqual(tool["parameters"]["type"], "OBJECT")
            self.assertTrue(callable(tool["handler"]))

    def test_keys_refused_when_app_not_in_front(self):
        from actions import screen_agent
        with mock.patch.object(screen_agent, "_focus", return_value=""), \
                mock.patch.object(screen_agent, "_front_is", return_value=False), \
                mock.patch("time.sleep"):
            out = screen_agent.screen_agent({"action": "type", "app": "notepad", "text": "hi"})
        self.assertIn("did not send any keys", out)

    def test_project_check_reads_without_running(self):
        from actions.project_check import project_check
        here = Path(__file__).resolve().parents[1] / "providers"
        out = project_check({"path": str(here)})
        self.assertIn("Python", out)

    def test_app_control_never_targets_unknown_app(self):
        from actions.app_control import app_control
        self.assertIn("not running", app_control({"action": "close", "app": "zz-no-such-app-zz"}))


if __name__ == "__main__":
    unittest.main()
