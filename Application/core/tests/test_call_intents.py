"""Offline tests for "call <name>": recognition, contact lookup and the Phone Link steps."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import call_intents, mouse_control  # noqa: E402


class MatchTests(unittest.TestCase):
    def test_calls(self):
        self.assertEqual(call_intents.match("Call Raju"),
                         {"who": "Raju", "app": "phone", "video": False})
        self.assertEqual(call_intents.match("Ira, please call Raju now")["who"], "Raju")
        self.assertEqual(call_intents.match("call raju on whatsapp")["app"], "whatsapp")
        self.assertTrue(call_intents.match("video call Amma on WhatsApp")["video"])
        self.assertEqual(call_intents.match("make a call to my mom")["who"], "mom")
        self.assertEqual(call_intents.match("call +91 98765 43210")["who"], "+91 98765 43210")

    def test_not_calls(self):
        for text in ("call it a day", "call me later", "what do you call a baby goat?",
                     "call the function twice", "callback", "recall raju",
                     "call this number from the list of all my contacts please now"):
            self.assertIsNone(call_intents.match(text), text)


class ResolveTests(unittest.TestCase):
    BOOK = {"Raju": "+91 98765 43210", "Amma": "9000000000"}

    def test_lookup(self):
        self.assertEqual(call_intents.resolve("raju", self.BOOK), ("Raju", "+919876543210"))
        self.assertEqual(call_intents.resolve("Raju anna", self.BOOK), ("Raju", "+919876543210"))
        self.assertEqual(call_intents.resolve("rajuu", self.BOOK), ("Raju", "+919876543210"))
        self.assertEqual(call_intents.resolve("Suresh", self.BOOK), ("Suresh", ""))
        self.assertEqual(call_intents.resolve("98765 43210", {}), ("98765 43210", "9876543210"))


class FakeSteps:
    def __init__(self, screen):
        self.screen = set(screen)       # names currently findable
        self.log = []

    def launch_phone_link(self):
        self.log.append("launch")

    def open_link(self, url):
        self.log.append(("link", url))

    def launch(self, app):
        self.log.append(("launch", app))

    def find(self, names, timeout, roles=()):
        for n in names:
            for have in self.screen:
                if have.lower() == n.lower():
                    return have
        return None

    def click(self, el):
        self.log.append(("click", el))
        if el == "Call":
            self.screen.add("End call")
        return True

    def type(self, text, el=None):
        self.log.append(("type", text, el))
        return True

    def press(self, keys):
        self.log.append(("press", keys))
        return True


class HandleTests(unittest.TestCase):
    def setUp(self):
        mouse_control.set_enabled(True)
        self.sleep = mock.patch.object(call_intents.time, "sleep", lambda s: None)
        self.sleep.start()

    def tearDown(self):
        self.sleep.stop()
        mouse_control.set_enabled(False)

    def test_calls_a_contact_by_name_in_phone_link(self):
        steps = FakeSteps({"Calls", "Search your contacts", "Raju", "Call"})
        out = call_intents.handle({"who": "raju", "app": "phone"}, steps=steps, book={},
                                  log=lambda t: None)
        self.assertEqual(out, "Calling raju through Phone Link.")
        self.assertIn(("press", "ctrl+1"), steps.log)
        self.assertIn(("type", "raju", "Search your contacts"), steps.log)
        self.assertEqual(steps.log[-1], ("click", "Call"))

    def test_known_number_is_typed(self):
        steps = FakeSteps({"Calls", "Search your contacts", "Call"})
        out = call_intents.handle({"who": "Raju", "app": "phone"}, steps=steps,
                                  book={"Raju": "+91 98765 43210"}, log=lambda t: None)
        self.assertIn("Calling Raju", out)
        self.assertIn(("type", "+919876543210", "Search your contacts"), steps.log)

    def test_phone_not_connected_says_so(self):
        steps = FakeSteps({"Calls", "Just connect your device", "Get started"})
        out = call_intents.handle({"who": "Raju", "app": "phone"}, steps=steps, book={},
                                  log=lambda t: None, start_task=lambda t: "AGENT")
        self.assertIn("isn't connected", out)

    def test_hands_over_to_the_task_agent_when_stuck(self):
        steps = FakeSteps({"Calls", "Search your contacts"})        # no contact found
        tasks = []
        out = call_intents.handle({"who": "Raju", "app": "phone"}, steps=steps, book={},
                                  log=lambda t: None, start_task=lambda t: tasks.append(t) or "AGENT")
        self.assertEqual(out, "AGENT")
        self.assertIn("Phone Link", tasks[0])

    def test_whatsapp_with_number(self):
        steps = FakeSteps({"Voice call"})
        out = call_intents.handle({"who": "Raju", "app": "whatsapp"}, steps=steps,
                                  book={"Raju": "+91 98765 43210"}, log=lambda t: None)
        self.assertIn("WhatsApp call", out)
        self.assertEqual(steps.log[0], ("link", "whatsapp://send?phone=919876543210"))

    def test_needs_computer_control(self):
        mouse_control.set_enabled(False)
        out = call_intents.handle({"who": "Raju"}, steps=FakeSteps(set()), book={})
        self.assertIn("Computer control is off", out)


if __name__ == "__main__":
    unittest.main()
