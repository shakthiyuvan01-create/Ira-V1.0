"""Offline tests for the task agent: a scripted "AI", a fake screen and fake input.

Nothing real is clicked, typed, launched or screenshotted.
"""
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import mouse_control, task_agent  # noqa: E402
from core.task_agent import Observation, TaskAgent  # noqa: E402


class FakeAct:
    def __init__(self):
        self.calls = []

    def click(self, target, button="left", clicks=1):
        self.calls.append(("click", target, button, clicks))
        return "click ok"

    def type_text(self, text, target=None, clear_first=False):
        self.calls.append(("type", text, target, clear_first))
        return "type ok"

    def press(self, keys):
        self.calls.append(("press", keys))
        return "press ok"

    def scroll(self, direction, amount, target=None):
        self.calls.append(("scroll", direction, amount))
        return "scroll ok"

    def focus_app(self, app):
        self.calls.append(("focus", app))
        return "focus ok"


def screen(elements=None, **kw):
    obs = Observation(app="arduino", title="Arduino IDE", width=1280, height=720,
                      elements_text="\n".join(f"{k}: button {v!r}" for k, v in (elements or {}).items()),
                      elements=dict(elements or {}), image_b64="", **kw)
    return lambda: obs


def script(*actions):
    replies = [json.dumps(a) if isinstance(a, dict) else a for a in actions]
    prompts = []

    def decide(prompt, image):
        prompts.append(prompt)
        return replies.pop(0)
    decide.prompts = prompts
    return decide


class _Base(unittest.TestCase):
    def setUp(self):
        mouse_control.set_enabled(True)
        self.act = FakeAct()
        self.launched = []
        self.named = {}          # controls the fake UI Automation can find by name

    def tearDown(self):
        mouse_control.set_enabled(False)

    def agent(self, decide, observe=None, **kw):
        kw.setdefault("locate", lambda name, role="", timeout=0, stop=None: self.named.get(name))
        kw.setdefault("settle", None)
        return TaskAgent("1. Open Arduino IDE. 2. File > Preferences.", observe=observe or screen(),
                         decide=decide, act=self.act, launch=lambda app: self.launched.append(app) or "Opened",
                         pause=0, watch_esc=False, **kw)


class LoopTests(_Base):
    def test_runs_actions_until_done(self):
        decide = script(
            {"action": "launch", "app": "Arduino IDE", "step": "1"},
            "Sure! ```json\n{\"action\": \"click\", \"element\": 3, \"step\": \"1\"}\n```",
            {"action": "type", "text": "C:\\Users\\me\\ArduinoProjects", "element": 3, "clear": True},
            {"action": "press", "keys": "enter"},
            {"action": "done", "summary": "Preferences saved."},
        )
        with mock.patch.object(TaskAgent, "_sleep", lambda self, s: None):
            result = self.agent(decide, observe=screen({3: "File"})).run()
        self.assertEqual(result.status, "done")
        self.assertEqual(result.message, "Preferences saved.")
        self.assertEqual(result.steps, 4)
        self.assertEqual(self.launched, ["Arduino IDE"])
        self.assertEqual([c[0] for c in self.act.calls], ["click", "type", "press"])
        self.assertEqual(self.act.calls[1][1:], ("C:\\Users\\me\\ArduinoProjects", "File", True))
        # Each turn tells the AI what already happened.
        self.assertIn("1. [1] Launch Arduino IDE -> Opened", decide.prompts[-1])
        self.assertIn("2. [1] Click control 3 'File' -> click ok", decide.prompts[-1])

    def test_screenshot_pixels_become_screen_coordinates(self):
        # A 1280-wide picture of a 2560-wide monitor that starts at x=-2560 (left of the main one).
        obs = screen(origin=(-2560.0, 0.0), scale=2.0)
        decide = script({"action": "click", "x": 100, "y": 50}, {"action": "done", "summary": "ok"})
        self.agent(decide, observe=obs).run()
        point = self.act.calls[0][1]
        self.assertEqual((point.x, point.y, point.origin), (-2360, 100, "vision"))

    def test_bad_element_is_reported_back_not_crashed(self):
        decide = script({"action": "click", "element": 99}, {"action": "done", "summary": "ok"})
        result = self.agent(decide).run()
        self.assertEqual(result.status, "done")
        self.assertIn("no control number 99", result.log[0])

    def test_ask_user_and_fail(self):
        result = self.agent(script({"action": "ask_user", "question": "Is the board plugged in?"})).run()
        self.assertEqual((result.status, result.message), ("asked", "Is the board plugged in?"))
        result = self.agent(script({"action": "fail", "reason": "Arduino IDE is not installed."})).run()
        self.assertEqual(result.status, "failed")

    def test_gives_up_after_three_unusable_replies(self):
        result = self.agent(script("hmm", "no idea", "???")).run()
        self.assertEqual(result.status, "failed")
        self.assertEqual(self.act.calls, [])

    def test_step_limit(self):
        decide = lambda prompt, image: '{"action":"press","keys":"tab"}'
        result = self.agent(decide, max_steps=3).run()
        self.assertEqual((result.status, result.steps), ("limit", 3))


class BatchTests(_Base):
    def test_one_ai_call_runs_several_actions(self):
        self.named = {"Preferences...": "PrefsItem", "OK": "OkButton"}
        decide = script(
            {"actions": [{"action": "launch", "app": "Arduino IDE"},
                         {"action": "click", "element": 3},           # stale after launch, but has no name
                         ]},
            {"actions": [{"action": "click", "element": 3, "name": "File"},
                         {"action": "click", "name": "Preferences..."},
                         {"action": "type", "text": "C:\\x", "name": "Sketchbook"},  # not found -> stop
                         {"action": "click", "name": "OK"}]},
            {"action": "done", "summary": "ok"},
        )
        result = self.agent(decide, observe=screen({3: "File"})).run()
        self.assertEqual(result.status, "done")
        self.assertEqual(len(decide.prompts), 3)
        # Round 1: the element number after a launch is refused, not clicked blindly.
        self.assertIn("SKIPPED", result.log[1])
        # Round 2: number on the fresh screen, then names found again locally.
        self.assertEqual([c[1] for c in self.act.calls], ["File", "PrefsItem"])
        self.assertIn("no control named 'Sketchbook'", result.log[4])
        self.assertEqual(len(result.log), 5)          # the OK click waited for a fresh look

    def test_done_in_a_batch_is_only_believed_on_a_fresh_screen(self):
        decide = script(
            {"actions": [{"action": "press", "keys": "enter"}, {"action": "done", "summary": "early"}]},
            {"action": "done", "summary": "checked"},
        )
        result = self.agent(decide).run()
        self.assertEqual((result.status, result.message), ("done", "checked"))

    def test_bare_list_reply(self):
        decide = script('[{"action":"press","keys":"tab"},{"action":"press","keys":"enter"}]',
                        {"action": "done", "summary": "ok"})
        self.agent(decide).run()
        self.assertEqual(self.act.calls, [("press", "tab"), ("press", "enter")])

    def test_time_budget(self):
        clock = iter(range(0, 10_000, 100))
        decide = lambda prompt, image: '{"action":"press","keys":"tab"}'
        with mock.patch.object(task_agent.time, "monotonic", lambda: float(next(clock))):
            result = self.agent(decide, time_budget=150).run()
        self.assertEqual(result.status, "limit")
        self.assertIn("minutes", result.message)

    def test_stops_when_the_same_action_keeps_failing(self):
        decide = lambda prompt, image: '{"action":"click","name":"Bluetooth"}'
        result = self.agent(decide).run()
        self.assertEqual(result.status, "failed")
        self.assertIn("three times", result.message)
        self.assertIn("failed twice", "\n".join(result.log))

    def test_open_url_is_limited_to_safe_links(self):
        self.assertTrue(task_agent._open_url("file:///C:/Windows/system32/cmd.exe").startswith("refused"))


class BusyAITests(_Base):
    def test_waits_and_retries_when_the_vision_ai_is_busy(self):
        replies = [RuntimeError("no vision provider answered (gemini: 503 UNAVAILABLE)"),
                   RuntimeError("no vision provider answered (gemini: 503 UNAVAILABLE)"),
                   '{"action":"press","keys":"enter"}', '{"action":"done","summary":"ok"}']

        def decide(prompt, image):
            r = replies.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        waits = []
        with mock.patch.object(TaskAgent, "_sleep", lambda self, s: waits.append(s)):
            result = self.agent(decide, retry_waits=(3, 6)).run()
        self.assertEqual(result.status, "done")
        self.assertEqual(self.act.calls, [("press", "enter")])
        self.assertEqual(waits[:2], [3, 6])

    def test_stops_cleanly_if_the_ai_stays_busy(self):
        def decide(prompt, image):
            raise RuntimeError("no vision provider answered (gemini: 503 UNAVAILABLE)")
        with mock.patch.object(TaskAgent, "_sleep", lambda self, s: None):
            result = self.agent(decide, retry_waits=(1, 1)).run()
        self.assertEqual(result.status, "failed")
        self.assertIn("overloaded", result.message)
        self.assertEqual(self.act.calls, [])


class SafetyTests(_Base):
    def test_refuses_when_computer_control_is_off(self):
        mouse_control.set_enabled(False)
        result = self.agent(script({"action": "press", "keys": "enter"})).run()
        self.assertEqual(result.status, "off")
        self.assertEqual(self.act.calls, [])

    def test_switching_off_mid_task_stops_it(self):
        def decide(prompt, image):
            mouse_control.set_enabled(False)      # the user hits the button while the AI thinks
            return '{"action":"press","keys":"enter"}'
        result = self.agent(decide).run()
        self.assertEqual(result.status, "off")
        self.assertEqual(self.act.calls, [])

    def test_stop_event(self):
        stop = threading.Event()

        def decide(prompt, image):
            stop.set()
            return '{"action":"press","keys":"enter"}'
        result = self.agent(decide, stop=stop).run()
        self.assertEqual(result.status, "stopped")
        self.assertEqual(self.act.calls, [])

    def test_files_stay_inside_home(self):
        with tempfile.TemporaryDirectory() as home:
            with mock.patch.object(task_agent, "_home", return_value=Path(home).resolve()):
                agent = self.agent(script())
                out = agent.execute({"action": "create_folder", "path": f"{home}/ArduinoProjects"}, None)
                self.assertTrue((Path(home) / "ArduinoProjects").is_dir(), out)
                out = agent.execute({"action": "create_folder", "path": "/etc/evil"}, None)
                self.assertTrue(out.startswith("refused"))

    def test_paste_file_uses_clipboard_and_ctrl_v(self):
        with tempfile.TemporaryDirectory() as home:
            sketch = Path(home) / "Downloads" / "smart_village.ino"
            sketch.parent.mkdir()
            sketch.write_text("void setup() {}\nvoid loop() {}\n")
            clip = []
            with mock.patch.object(task_agent, "_home", return_value=Path(home).resolve()), \
                 mock.patch.object(task_agent, "_set_clipboard", clip.append):
                agent = self.agent(script())
                found = agent.execute({"action": "find_file", "name": "smart_village.ino"}, None)
                self.assertIn(str(sketch.resolve()), found)
                agent.execute({"action": "paste_file", "path": str(sketch)}, None)
        self.assertEqual(clip, ["void setup() {}\nvoid loop() {}\n"])
        self.assertEqual(self.act.calls[-1], ("press", "ctrl+v"))


class RecognitionTests(unittest.TestCase):
    STEPS = ("1. Open Arduino IDE and go to File → Preferences.\n"
             "2. In Sketchbook location, enter C:\\Users\\shakt\\ArduinoProjects and click OK.\n"
             "3. Close Arduino IDE and open it again.")

    def test_prefixed_and_pasted_tasks(self):
        self.assertEqual(task_agent.match_task("Do this task: " + self.STEPS), self.STEPS)
        self.assertEqual(task_agent.match_task("Ira, follow these steps\n" + self.STEPS), self.STEPS)
        self.assertEqual(task_agent.match_task(self.STEPS), self.STEPS)
        self.assertTrue(task_agent.match_task("do this task: open notepad and type hello"))
        ask = ("Open Gmail and write the Gmail to someone@example.com that I am busy. "
               "The subject is \"I am busy,\" and the order is high. Just okay. do this tak")
        self.assertTrue(task_agent.match_task(ask).startswith("Open Gmail"))
        self.assertTrue(task_agent.match_task("open notepad and type hi, do this task."))

    def test_pasted_steps_without_numbers(self):
        # Exactly how the steps arrived from the chat box on the user's PC.
        pasted = ("Open Arduino IDE and go to File → Preferences.\n"
                  "In Sketchbook location, enter C:\\Users\\shakt\\ArduinoProjects and click OK.\n"
                  "Close Arduino IDE and open it again.\n"
                  "Click the books icon on the left to open Library Manager. Install these:\n"
                  "LiquidCrystal I2C by Frank de Brabander\n"
                  "DHT sensor library by Adafruit (click Install All if asked)\n"
                  "Add the code: open smart_village.ino, copy all of it, and paste it into a new sketch.")
        self.assertEqual(task_agent.match_task(pasted), pasted)
        self.assertIsNone(task_agent.match_task("Open the pod bay doors?\nplease\nnow"))
        self.assertIsNone(task_agent.match_task("open chrome\nwhat is this\nhello there"))

    def test_not_a_task(self):
        for text in ("open chrome", "what are the steps to bake bread?",
                     "1. eggs\n2. milk\n3. flour", "do this task"):
            self.assertIsNone(task_agent.match_task(text), text)

    def test_stop_command(self):
        for text in ("stop the task", "Ira, cancel the task", "abort task now"):
            self.assertTrue(task_agent.is_stop_command(text), text)
        self.assertFalse(task_agent.is_stop_command("stop the music"))


class BackgroundTests(unittest.TestCase):
    def tearDown(self):
        mouse_control.set_enabled(False)

    def test_start_requires_computer_control(self):
        mouse_control.set_enabled(False)
        self.assertIn("Computer control is off", task_agent.start("1. open notepad"))

    def test_start_runs_and_reports(self):
        mouse_control.set_enabled(True)
        done = threading.Event()
        results, statuses = [], []
        task_agent.add_status_listener(statuses.append)
        reply = task_agent.start(
            "1. press enter", log=lambda t: None,
            finished=lambda r: (results.append(r), done.set()),
            observe=screen(), decide=script({"action": "press", "keys": "enter"},
                                            {"action": "done", "summary": "All done."}),
            act=FakeAct(), pause=0, watch_esc=False, settle=None)
        self.assertIn("Starting the task", reply)
        self.assertTrue(done.wait(5))
        self.assertEqual(results[0].message, "All done.")
        self.assertEqual(statuses[-1], "")
        self.assertTrue(any(s.startswith("STEP 1: Press enter") for s in statuses))


if __name__ == "__main__":
    unittest.main()
