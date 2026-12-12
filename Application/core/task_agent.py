"""Task agent: carry out a multi-step job on the PC, planning several actions per look.

    "Do this task: 1. Open Arduino IDE and go to File > Preferences. 2. ..."

Each round the agent
  1. reads the front window's named controls (Windows UI Automation, via
     core/screenview) and takes a screenshot of that monitor,
  2. sends both, with the task and what it has done so far, to the vision model
     (core/vision, Gemini with "thinking" off so a reply takes ~1-3 s instead of
     10-20 s; then Groq/OpenRouter; never the local CPU model, which takes minutes),
  3. gets back a short BATCH of actions (up to MAX_BATCH) as JSON, and
  4. runs them through core/screenact one after another. Actions after the first
     one that changes the screen name their control ("name":"OK") and are found
     again on the fresh screen locally, through UI Automation, with no AI call.
     If a named control is not there, the batch stops and the AI looks again.
It repeats until the model sees the task is done, needs the user, or gives up.

Why batches: the first version asked the AI once per click and waited a fixed
time after each one. With a thinking model that was 15-30 s per click, so a
40-click job took 20-30 minutes. A batch of 4-6 actions per look, a model that
answers in a couple of seconds, and waiting for the screen to settle instead of
sleeping make the same job take a minute or two.

Safety
  * Nothing runs unless COMPUTER CONTROL (core/mouse_control) is on; switching it
    off stops the task before its next action.
  * Esc (held for a moment) stops the task, as do "stop the task" and the
    screen-corner failsafe.
  * At most MAX_STEPS actions and TIME_BUDGET_S seconds per task. Files are only
    created or read inside the user's home folder.
"""
from __future__ import annotations

import base64
import io
import json
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

MAX_STEPS = 60
MAX_BATCH = 6
TIME_BUDGET_S = 6 * 60
MAX_IMAGE_SIDE = 1280
MAX_PASTE_BYTES = 400_000
_STEP_PAUSE_S = 0.15
# Actions after which the screen is expected to change, so element numbers from the
# last look no longer apply and the screen is given a moment to settle.
_CHANGES_SCREEN = {"launch", "focus", "click", "press", "scroll", "paste_file"}

ACTIONS_HELP = """\
Reply with ONE JSON object and nothing else:
{"actions":[ ...1 to 6 actions, run in order... ], "expect":"<what the screen should show after them>"}

Actions:
{"action":"launch","app":"Arduino IDE"}                      start a program (by its Start-menu name)
{"action":"open_url","url":"https://..."}                     open a web page / app link (ms-settings:, tel:, whatsapp:) in its default app
{"action":"focus","app":"arduino"}                            bring a running program to the front
{"action":"click","name":"OK","role":"button"}                click a control by its visible name (role optional)
{"action":"click","element":12}                               click a control by its number in the list (ONLY valid as the first action, or before anything changed the screen)
{"action":"click","x":640,"y":300}                            click a point in the SCREENSHOT's pixels (only when the control is not in the list)
   optional for click: "button":"right", "clicks":2
{"action":"type","text":"C:\\\\Users\\\\me\\\\Projects","name":"Sketchbook location","clear":true}   type into a field (name/element optional = the focused field)
{"action":"press","keys":"enter"}                             a key or chord: enter, esc, tab, ctrl+a, ctrl+v, alt+f4, ctrl+shift+n
{"action":"scroll","direction":"down","amount":5}            scroll where the mouse is (or "name"/"element" to scroll that list)
{"action":"wait_for","name":"Preferences","seconds":8}        wait until a control or window with that name appears (max 15 s)
{"action":"wait","seconds":2}                                 let something load (max 15)
{"action":"create_folder","path":"C:\\\\Users\\\\me\\\\ArduinoProjects"}   make a folder (and parents) inside the user's home folder
{"action":"find_file","name":"smart_village.ino"}             search the user's folders for a file; the paths come back next turn
{"action":"paste_file","path":"C:\\\\...\\\\smart_village.ino"}   put a text file's whole content on the clipboard and press Ctrl+V into the focused place
{"action":"ask_user","question":"..."}                        stop and ask the user (something only a person can do or decide)
{"action":"done","summary":"..."}                             the screen NOW shows every step of the task finished
{"action":"fail","reason":"..."}                              it cannot be done
Add "step":"<which numbered step you are on>" to every action.
"""

PROMPT = """You are IRA's computer-use agent, operating the user's Windows PC to finish a task FAST.

TASK (follow the steps in order):
{task}

WHAT YOU HAVE DONE SO FAR (oldest first):
{history}

THE SCREEN NOW
Front window: {title} ({app}) on a {width}x{height} screenshot (attached).
Open windows: {windows}
Named controls in that window, as "number: role 'name'":
{elements}
{extra}
RULES
- Plan as many actions as you can confidently predict (up to 6), e.g. launch the app,
  wait_for its window, click a menu, click the menu item. After the batch you get a fresh
  screenshot. Stop a batch where you cannot know what will appear next.
- After anything that changes the screen, refer to controls by "name" (their visible text),
  not by number: numbers only describe the screen as it is now.
- Check the history: if an action FAILED or did nothing, do not repeat it the same way.
  Try another way (another name, keyboard shortcut, x/y on the screenshot).
- Prefer keyboard shortcuts and direct ways in: e.g. ctrl+l then type a URL in a browser,
  ms-settings: links for Windows settings, the app's own search box.
- Writing an email in Gmail: open_url
  https://mail.google.com/mail/?view=cm&fs=1&to=<address>&su=<subject>&body=<body> (URL-encoded)
  opens a filled-in draft in one step. Gmail has no priority/importance setting: say so in the
  summary instead of searching for one. Never press Send unless the task says to send.
  The body is what the user wants to tell the recipient (e.g. "I am busy"), written as a short
  natural message, not leftover words of the request such as "just okay" or "do this task".
- Typing new text into an editor that opened an old document or tab (Notepad restores its
  tabs): press ctrl+n for a new one first, unless the task says to edit that document.
- A wait_for that timed out does not mean the action failed: look at the screenshot.
- "done" only when the screenshot shows the task finished; put it alone in the batch.
- To put long code or text into an editor, use paste_file (after ctrl+a if it must replace
  everything), never type it out.
- A dialog that says a folder does not exist: use create_folder, then pick it or type its path.
- Do not close or click IRA's own window. Do not install other software, sign in, or buy
  anything unless the task says so.
- Physical things you cannot see or do (wiring, plugging a board in, checking an LED):
  use ask_user once the on-screen steps are done.

{actions}"""


class TaskStopped(Exception):
    pass


@dataclass
class Observation:
    app: str = ""
    title: str = ""
    elements_text: str = "(none read)"
    elements: dict = field(default_factory=dict)       # number -> screenview.Element
    windows: str = ""                                    # "app: title; ..." of open windows
    digest: str = ""                                     # changes when the screen changes
    image_b64: str = ""
    width: int = 0
    height: int = 0
    # screen = origin + image_px * scale
    origin: tuple[float, float] = (0.0, 0.0)
    scale: float = 1.0


@dataclass
class TaskResult:
    status: str            # done | asked | failed | stopped | off | limit
    message: str
    steps: int = 0
    log: list[str] = field(default_factory=list)


# ── Pieces that touch the real machine (all replaceable for tests) ─────────

def observe_screen() -> Observation:
    from core import screenview
    view = screenview.look(budget_s=2.5)
    lines, elements = [], {}
    for el in view.elements[:120]:
        name = (el.name or el.value or "").strip().replace("\n", " ")
        if not name:
            continue
        elements[el.eid] = el
        state = "" if el.enabled else " (disabled)"
        lines.append(f"{el.eid}: {el.role} {name[:70]!r}{state}")
    if view.source == "self":
        text = ("(IRA's own window is in front. Launch or focus the program the task is in; "
                "never click IRA's window.)")
    elif lines:
        text = "\n".join(lines)
    else:
        text = ("(no named controls could be read" + (f": {view.reason}" if view.reason else "")
                + ". Use x/y on the screenshot.)")
    windows = "; ".join(f"{a}: {t[:50]}" for a, t in (view.windows or [])[:12] if t) or "(unknown)"
    obs = Observation(app=view.app, title=view.title, elements_text=text, elements=elements,
                      windows=windows, digest=view.stable_digest or view.digest)
    try:
        image, monitor, px = screenview.capture(screenview.monitor_rect(view))
        image = image.convert("RGB")
        ratio = min(1.0, MAX_IMAGE_SIDE / float(max(image.size)))
        if ratio < 1.0:
            image = image.resize((int(image.width * ratio), int(image.height * ratio)))
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=72)
        obs.image_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        obs.width, obs.height = image.size
        obs.origin = (float(monitor["left"]), float(monitor["top"]))
        obs.scale = 1.0 / (px * ratio)
    except Exception as exc:
        print(f"[TaskAgent] screenshot failed: {exc}")
    return obs


def ask_model(prompt: str, image_b64: str) -> str:
    """Fast planning call: Gemini without thinking, then the other cloud vision
    providers. The local Ollama model is skipped unless TASK_AGENT_ALLOW_OLLAMA=1,
    because on a CPU it takes minutes per screenshot, which is what made tasks
    last 20-30 minutes."""
    import os
    from core import vision
    skip = () if os.getenv("TASK_AGENT_ALLOW_OLLAMA", "").strip() == "1" else ("ollama",)
    return vision.describe(prompt, image_b64, "image/jpeg", skip=skip, fast=True)


def locate(name: str, role: str = "", timeout: float = 0.0, stop: threading.Event | None = None):
    """Find a control by its visible name on the current screen, through UI
    Automation only (no AI call). Waits up to `timeout` seconds for it to appear.
    Returns the screenview Element, or None."""
    from core import screenview
    deadline = time.monotonic() + max(0.0, timeout)
    roles = [role] if role else []
    while True:
        view = screenview.look(budget_s=1.5)
        hit = view.first(name, roles=roles) if name else None
        if hit is None and roles:
            hit = view.first(name)
        if hit is not None:
            return hit
        if time.monotonic() >= deadline or (stop is not None and stop.is_set()):
            return None
        time.sleep(0.25)


def window_with(name: str) -> bool:
    """True when an open window's title contains `name`."""
    from core import screenview
    want = str(name or "").lower()
    try:
        return any(want in str(t).lower() or want in str(a).lower()
                   for a, t in screenview.all_windows())
    except Exception:
        return False


def settle(timeout: float = 2.5, stop: threading.Event | None = None) -> None:
    """Wait (briefly) for the screen to stop changing instead of sleeping a fixed time.

    Uses a 48x48 greyscale fingerprint of the screen (a few ms), not a UI
    Automation walk: on this PC a tree walk can take 2-3 s, so polling the tree
    to see whether a menu has opened would cost more than the click itself."""
    from core import screenview
    deadline = time.monotonic() + max(0.2, timeout)
    time.sleep(0.12)
    last, since = screenview._digest_pixels(), time.monotonic()
    if not last:
        time.sleep(min(0.5, timeout))
        return
    while time.monotonic() < deadline:
        if stop is not None and stop.is_set():
            return
        time.sleep(0.1)
        now = screenview._digest_pixels()
        if now != last:
            last, since = now, time.monotonic()
        elif time.monotonic() - since >= 0.3:
            return


def wait_new_window(before: set, timeout: float = 6.0, stop: threading.Event | None = None) -> bool:
    """Wait until a window that was not open in `before` appears."""
    from core import screenview
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if stop is not None and stop.is_set():
            return False
        try:
            if set(screenview.all_windows()) - before:
                return True
        except Exception:
            return False
        time.sleep(0.2)
    return False


def _open_url(url: str) -> str:
    import os
    import subprocess
    url = str(url or "").strip()
    if not re.match(r"^(https?|ms-settings|tel|whatsapp|mailto|ms-[a-z-]+):", url, re.IGNORECASE):
        return "refused: only web, settings, tel:, whatsapp: and mailto: links can be opened"
    if sys.platform.startswith("win"):
        os.startfile(url)        # noqa: S606 - the default handler for that link type
    elif sys.platform == "darwin":
        subprocess.Popen(["open", url])
    else:
        subprocess.Popen(["xdg-open", url])
    return f"opened {url}"


def _launch(app: str) -> str:
    from actions.open_app import open_app
    return str(open_app(parameters={"app_name": app}))


def _home() -> Path:
    return Path.home().resolve()


def _inside_home(path: str) -> Path | None:
    try:
        p = Path(str(path).strip().strip('"')).expanduser().resolve()
    except Exception:
        return None
    home = _home()
    return p if p == home or home in p.parents else None


def _find_file(name: str, roots: list[Path] | None = None, limit: int = 8) -> list[str]:
    name = Path(str(name).strip().strip('"')).name
    if not name:
        return []
    home = _home()
    roots = roots or [home / d for d in ("Desktop", "Downloads", "Documents", "OneDrive")] + [home]
    found: list[str] = []
    deadline = time.monotonic() + 6.0
    for root in roots:
        if not root.is_dir():
            continue
        try:
            for path in root.rglob(name):
                if any(part.startswith(".") or part in ("AppData", "node_modules")
                       for part in path.parts[len(home.parts):]):
                    continue
                s = str(path)
                if s not in found:
                    found.append(s)
                if len(found) >= limit or time.monotonic() > deadline:
                    return found
        except Exception:
            continue
    return found


def _set_clipboard(text: str) -> None:
    import pyperclip
    pyperclip.copy(text)


# ── Stop controls ─────────────────────────────────────────────────────────

class _EscWatcher(threading.Thread):
    """Sets `stop` when the user presses Esc (Windows). The agent's own Esc
    presses are ignored while `muted` is set."""

    def __init__(self, stop: threading.Event):
        super().__init__(daemon=True, name="task-agent-esc")
        self.stop = stop
        self.muted = threading.Event()
        self.finished = threading.Event()

    def run(self) -> None:
        if not sys.platform.startswith("win"):
            return
        try:
            import ctypes
            state = ctypes.windll.user32.GetAsyncKeyState
        except Exception:
            return
        held = 0
        while not self.finished.is_set() and not self.stop.is_set():
            if not self.muted.is_set() and state(0x1B) & 0x8000:     # VK_ESCAPE
                held += 1
                if held >= 3:                 # ~150 ms: a real key press, not noise
                    self.stop.set()
                    return
            else:
                held = 0
            time.sleep(0.05)


# ── The agent ─────────────────────────────────────────────────────────────

def _json_objects(text: str):
    """Every top-level JSON object or array in `text`, in order."""
    i = 0
    while i < len(text):
        if text[i] in "{[":
            open_ch, close_ch = text[i], "}" if text[i] == "{" else "]"
            depth, in_str, esc = 0, False, False
            for j in range(i, len(text)):
                ch = text[j]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
                    if depth == 0:
                        try:
                            yield json.loads(text[i:j + 1])
                            i = j
                        except json.JSONDecodeError:
                            pass
                        break
        i += 1


def parse_actions(reply: str) -> list[dict]:
    """The actions in a model reply: {"actions":[...]}, a bare list, or one action."""
    text = str(reply or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    for obj in _json_objects(text):
        items = None
        if isinstance(obj, dict) and isinstance(obj.get("actions"), list):
            items = obj["actions"]
        elif isinstance(obj, list):
            items = obj
        elif isinstance(obj, dict) and obj.get("action"):
            items = [obj]
        if items:
            actions = [a for a in items if isinstance(a, dict) and a.get("action")]
            if actions:
                return actions
    raise ValueError(f"no action in the model's reply: {text[:160]!r}")


def parse_action(reply: str) -> dict:
    """The first action in a model reply."""
    return parse_actions(reply)[0]


class _Stale(Exception):
    """A batched action refers to the screen as it was before the batch changed it."""


class TaskAgent:
    def __init__(self, task: str, *,
                 observe: Callable[[], Observation] = observe_screen,
                 decide: Callable[[str, str], str] = ask_model,
                 act=None,
                 launch: Callable[[str], str] = _launch,
                 locate: Callable[..., Any] = locate,
                 settle: Callable[..., None] | None = settle,
                 open_url: Callable[[str], str] = _open_url,
                 progress: Callable[[int, str], None] | None = None,
                 stop: threading.Event | None = None,
                 max_steps: int = MAX_STEPS,
                 max_batch: int = MAX_BATCH,
                 time_budget: float = TIME_BUDGET_S,
                 pause: float = _STEP_PAUSE_S,
                 watch_esc: bool = True,
                 retry_waits: tuple[float, ...] = (2, 5, 10, 20)):
        self.task = task.strip()
        self.observe = observe
        self.decide = decide
        self.launch = launch
        self.locate = locate
        self.settle = settle
        self.open_url = open_url
        self.progress = progress or (lambda n, text: None)
        self.stop = stop or threading.Event()
        self.max_steps = max_steps
        self.max_batch = max(1, max_batch)
        self.time_budget = time_budget
        self.pause = pause
        self.watch_esc = watch_esc
        self.retry_waits = tuple(retry_waits)
        self.history: list[str] = []
        self.extra = ""
        self.ai_calls = 0
        if act is None:
            from core import screenact
            act = screenact
        self.act = act
        self._esc: _EscWatcher | None = None
        self._fresh = True          # is `obs` still what the screen shows?

    # -- helpers --
    def _check(self) -> None:
        from core import mouse_control
        if self.stop.is_set():
            raise TaskStopped("stopped")
        if not mouse_control.is_enabled():
            raise TaskStopped("off")

    def _sleep(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self._check()
            time.sleep(min(0.1, max(0.0, end - time.monotonic())))

    def _settle(self, timeout: float = 2.5) -> None:
        if self.settle is None:
            return
        try:
            self.settle(timeout, self.stop)
        except Exception:
            self._sleep(0.5)
        self._check()

    def _point(self, obs: Observation, action: dict):
        from core.screenact import Point
        x = obs.origin[0] + float(action["x"]) * obs.scale
        y = obs.origin[1] + float(action["y"]) * obs.scale
        return Point(int(round(x)), int(round(y)), origin="vision", label=str(action.get("note", "")))

    def _by_name(self, action: dict, timeout: float = 1.5):
        name = str(action.get("name") or "").strip()
        el = self.locate(name, str(action.get("role") or ""), timeout, self.stop)
        if el is None:
            raise _Stale(f"no control named {name!r} is on screen now")
        return el

    def _target(self, obs: Observation, action: dict):
        has_name = bool(str(action.get("name") or "").strip())
        if action.get("element") is not None and (self._fresh or not has_name):
            if not self._fresh:
                raise _Stale(f"control number {action['element']} was from the screen before it changed")
            try:
                el = obs.elements.get(int(action["element"]))
            except (TypeError, ValueError):
                el = None
            if el is None:
                if has_name:
                    return self._by_name(action)
                raise ValueError(f"there is no control number {action['element']} on screen now")
            return el
        if has_name:
            return self._by_name(action)
        if action.get("x") is not None and action.get("y") is not None:
            if not self._fresh:
                raise _Stale("x/y positions were measured on the screen before it changed")
            return self._point(obs, action)
        return None

    def _windows(self) -> set | None:
        if self.settle is None:
            return None
        try:
            from core import screenview
            return set(screenview.all_windows())
        except Exception:
            return None

    def _press(self, keys: str) -> str:
        if self._esc and "esc" in keys.lower():
            self._esc.muted.set()
        try:
            return str(self.act.press(keys))
        finally:
            if self._esc:
                time.sleep(0.25)
                self._esc.muted.clear()

    # -- one action --
    def execute(self, action: dict, obs: Observation) -> str:
        kind = str(action.get("action", "")).lower()
        if kind in ("launch", "open_url"):
            before = self._windows()
            if kind == "launch":
                result = self.launch(str(action.get("app", "")))
            else:
                result = self.open_url(str(action.get("url", "")))
            # Wait for the program's window to show up, then for it to finish drawing,
            # rather than a fixed time.
            if self.settle is not None and before is not None:
                try:
                    wait_new_window(before, 6.0, self.stop)
                except Exception:
                    pass
            self._settle(2.5)
            return result
        if kind == "focus":
            return str(self.act.focus_app(str(action.get("app", ""))))
        if kind == "click":
            target = self._target(obs, action)
            if target is None:
                raise ValueError("click needs a name, an element number or x/y")
            return str(self.act.click(target, button=str(action.get("button") or "left"),
                                      clicks=int(action.get("clicks") or 1)))
        if kind == "type":
            target = self._target(obs, action)
            return str(self.act.type_text(str(action.get("text", "")), target=target,
                                          clear_first=bool(action.get("clear"))))
        if kind == "press":
            return self._press(str(action.get("keys") or "enter"))
        if kind == "scroll":
            target = self._target(obs, action)
            return str(self.act.scroll(str(action.get("direction") or "down"),
                                       int(action.get("amount") or 3), target=target))
        if kind == "wait_for":
            name = str(action.get("name") or action.get("text") or "").strip()
            seconds = max(0.5, min(float(action.get("seconds") or 8), 15.0))
            if not name:
                self._sleep(seconds)
                return f"waited {seconds:g}s"
            deadline = time.monotonic() + seconds
            while True:
                if window_with(name) or self.locate(name, "", 0.0, self.stop) is not None:
                    return f"{name!r} is on screen"
                if time.monotonic() >= deadline:
                    raise _Stale(f"{name!r} did not appear within {seconds:g}s")
                self._sleep(0.3)
        if kind == "wait":
            seconds = max(0.5, min(float(action.get("seconds") or 2), 15.0))
            self._sleep(seconds)
            return f"waited {seconds:g}s"
        if kind == "create_folder":
            path = _inside_home(action.get("path", ""))
            if path is None:
                return "refused: folders can only be created inside the user's home folder"
            path.mkdir(parents=True, exist_ok=True)
            return f"folder ready: {path}"
        if kind == "find_file":
            paths = _find_file(str(action.get("name", "")))
            self.extra = ("Files found: " + "; ".join(paths)) if paths else \
                f"No file called {action.get('name')!r} was found in the user's folders."
            return self.extra
        if kind == "paste_file":
            path = _inside_home(action.get("path", ""))
            if path is None or not path.is_file():
                return "refused: that file does not exist inside the user's home folder"
            if path.stat().st_size > MAX_PASTE_BYTES:
                return "refused: the file is too big to paste"
            _set_clipboard(path.read_text(encoding="utf-8", errors="replace"))
            time.sleep(0.15)
            return "pasted the file: " + self._press("ctrl+v")
        raise ValueError(f"unknown action {kind!r}")

    def _label(self, action: dict, obs: Observation) -> str:
        label = describe_action(action)
        if action.get("element") is not None and self._fresh:
            try:
                el = obs.elements.get(int(action["element"]))
                if el is not None:
                    name = el if isinstance(el, str) else (el.name or el.value or "")
                    label = label.replace(f"control {action['element']}",
                                          f"control {action['element']} {str(name)[:40]!r}", 1)
            except (TypeError, ValueError):
                pass
        return label

    # -- the loop --
    def run(self) -> TaskResult:
        from core import mouse_control
        if not mouse_control.is_enabled():
            return TaskResult("off", mouse_control.OFF_MESSAGE)
        if self.watch_esc:
            self._esc = _EscWatcher(self.stop)
            self._esc.start()
        if self.settle is not None:
            try:
                from core import screenview
                screenview.forget_slow_windows()   # a slow read earlier must not blind this task
            except Exception:
                pass
        steps = 0
        failures = 0
        busy = 0
        stuck = 0
        repeats: dict[str, int] = {}
        last_digest = None
        started = time.monotonic()
        try:
            while steps < self.max_steps:
                self._check()
                if self.time_budget and time.monotonic() - started > self.time_budget:
                    return TaskResult("limit", f"I stopped after {int(self.time_budget // 60)} minutes "
                                      f"and {steps} actions without finishing.", steps, self.history)
                obs = self.observe()
                self._fresh = True
                self._check()
                prompt = PROMPT.format(
                    task=self.task,
                    history="\n".join(self.history[-30:]) or "(nothing yet)",
                    title=obs.title or "(untitled)", app=obs.app or "?",
                    width=obs.width, height=obs.height,
                    windows=obs.windows or "(unknown)",
                    elements=obs.elements_text,
                    extra=(self.extra + "\n") if self.extra else "",
                    actions=ACTIONS_HELP,
                )
                self.extra = ""
                # The planner must SEE the screen, so only vision models are asked
                # (core/vision). When they are busy (Gemini 503s at peak times) the
                # agent waits and asks again rather than handing the task to a
                # text-only chat model, which can only tell the user to do it by hand.
                try:
                    t0 = time.monotonic()
                    reply = self.decide(prompt, obs.image_b64)
                    self.ai_calls += 1
                    print(f"[TaskAgent] plan {self.ai_calls} in {time.monotonic() - t0:.1f}s")
                except TaskStopped:
                    raise
                except Exception as exc:
                    busy += 1
                    if busy > len(self.retry_waits):
                        return TaskResult(
                            "failed",
                            f"The vision AI isn't answering right now ({_short_error(exc)}), so I paused "
                            f"after {steps} actions. Say the task again in a minute and I'll start over.",
                            steps, self.history)
                    wait = self.retry_waits[busy - 1]
                    self.progress(steps, f"AI busy, retrying in {wait:g}s")
                    self._sleep(wait)
                    continue
                busy = 0
                try:
                    actions = parse_actions(reply)
                except Exception as exc:
                    failures += 1
                    self.history.append(f"(your last reply had no usable JSON action: {str(exc)[:100]})")
                    if failures >= 3:
                        return TaskResult("failed", f"The AI stopped answering usefully: {exc}",
                                          steps, self.history)
                    continue
                failures = 0

                # A finishing action counts only when it comes first, i.e. the model
                # is looking at the finished screen, not predicting it.
                first = str(actions[0].get("action", "")).lower()
                if first == "done":
                    return TaskResult("done", str(actions[0].get("summary") or "Task finished."),
                                      steps, self.history)
                if first == "ask_user":
                    return TaskResult("asked", str(actions[0].get("question")
                                                   or "I need your help to continue."),
                                      steps, self.history)
                if first == "fail":
                    return TaskResult("failed", str(actions[0].get("reason")
                                                    or "I couldn't finish the task."),
                                      steps, self.history)

                # Same screen as last round and nothing worked: say so, so the model
                # changes approach instead of repeating itself.
                if last_digest is not None and obs.digest and obs.digest == last_digest:
                    stuck += 1
                    if stuck >= 2:
                        self.history.append("(the screen has not changed for the last rounds: "
                                            "your actions are not working, use a different way)")
                else:
                    stuck = 0
                last_digest = obs.digest

                for action in actions[:self.max_batch]:
                    kind = str(action.get("action", "")).lower()
                    if kind in ("done", "ask_user", "fail"):
                        break                       # re-check on a fresh screen first
                    if steps >= self.max_steps:
                        break
                    label = self._label(action, obs)
                    steps += 1
                    self.progress(steps, label)
                    self._check()
                    stale = False
                    try:
                        outcome = self.execute(action, obs)
                    except TaskStopped:
                        raise
                    except _Stale as exc:
                        outcome, stale = f"SKIPPED: {exc}", True
                    except Exception as exc:
                        outcome = f"FAILED: {exc}"
                    outcome = str(outcome)
                    self.history.append(f"{steps}. {label} -> {outcome[:200]}")
                    failed = stale or outcome.startswith(("FAILED", "refused")) or " FAILED" in outcome[:40]
                    if failed:
                        sig = json.dumps({k: v for k, v in action.items() if k not in ("step", "note")},
                                         sort_keys=True)
                        repeats[sig] = repeats.get(sig, 0) + 1
                        if repeats[sig] >= 3:
                            return TaskResult(
                                "failed", f"I tried \"{describe_action(action)}\" three times and it kept "
                                f"failing ({outcome[:120]}), so I stopped instead of looping.",
                                steps, self.history)
                        if repeats[sig] == 2:
                            self.history.append("(that exact action has now failed twice: do NOT repeat "
                                                "it, do something different or ask_user)")
                    if mouse_control.OFF_MESSAGE[:24] in outcome:
                        raise TaskStopped("off")
                    if failed:
                        break                       # look again before going on
                    if kind in _CHANGES_SCREEN:
                        self._fresh = False
                        if kind in ("click", "press", "paste_file") and self.settle is not None:
                            self._settle(1.2)
                    if self.pause:
                        self._sleep(self.pause)
            return TaskResult("limit", f"I stopped after {self.max_steps} actions without finishing.",
                              steps, self.history)
        except TaskStopped as stop:
            if str(stop) == "off":
                return TaskResult("off", "Stopped: computer control was switched off.", steps, self.history)
            return TaskResult("stopped", "Task stopped.", steps, self.history)
        except Exception as exc:
            if type(exc).__name__ == "FailSafeException":
                mouse_control.set_enabled(False)
                return TaskResult("stopped", "Failsafe triggered: the cursor hit a screen corner, "
                                  "so I stopped the task and switched computer control off.",
                                  steps, self.history)
            return TaskResult("failed", f"The task stopped with an error: {exc}", steps, self.history)
        finally:
            if self._esc:
                self._esc.finished.set()


def _short_error(exc: Exception) -> str:
    text = str(exc)
    for code, words in (("503", "the service is overloaded"), ("429", "the free quota is used up"),
                        ("RESOURCE_EXHAUSTED", "the free quota is used up"),
                        ("401", "the API key was refused"), ("403", "the API key was refused")):
        if code in text:
            return words
    if "no vision provider" in text:
        return "no vision AI is set up or reachable"
    return text[:120]


def describe_action(action: dict) -> str:
    kind = str(action.get("action", "")).lower()
    step = f"[{action['step']}] " if action.get("step") else ""
    if kind == "click":
        if action.get("name") and action.get("element") is None:
            what = repr(str(action["name"])[:40])
        elif action.get("element") is not None:
            what = f"control {action['element']}"
        else:
            what = f"({action.get('x')}, {action.get('y')})"
        how = {2: "Double-click", 3: "Triple-click"}.get(int(action.get("clicks") or 1), "Click")
        if action.get("button") == "right":
            how = "Right-click"
        text = f"{how} {what}"
    elif kind == "type":
        t = str(action.get("text", ""))
        text = f"Type {t[:40]!r}" + ("…" if len(t) > 40 else "")
    elif kind == "press":
        text = f"Press {action.get('keys')}"
    elif kind in ("launch", "focus"):
        text = f"{kind.capitalize()} {action.get('app')}"
    elif kind in ("create_folder", "paste_file"):
        text = f"{kind.replace('_', ' ').capitalize()} {action.get('path')}"
    elif kind == "find_file":
        text = f"Find {action.get('name')}"
    elif kind == "open_url":
        text = f"Open {action.get('url')}"
    elif kind == "wait_for":
        text = f"Wait for {action.get('name') or action.get('text')!r}"
    elif kind == "scroll":
        text = f"Scroll {action.get('direction', 'down')}"
    elif kind == "wait":
        text = f"Wait {action.get('seconds', 2)}s"
    else:
        text = kind
    note = str(action.get("note") or "").strip()
    return step + text + (f" — {note[:60]}" if note else "")


# ── Running one task at a time in the background ──────────────────────────

_current: dict[str, Any] = {"agent": None, "thread": None}
_current_lock = threading.Lock()
_listeners: list[Callable[[str], None]] = []


def add_status_listener(callback: Callable[[str], None]) -> None:
    """callback(text) gets "" when no task runs, else the current step."""
    if callback not in _listeners:
        _listeners.append(callback)


def _status(text: str) -> None:
    for cb in list(_listeners):
        try:
            cb(text)
        except Exception:
            pass


def is_running() -> bool:
    with _current_lock:
        thread = _current["thread"]
        return bool(thread and thread.is_alive())


def stop_current() -> bool:
    with _current_lock:
        agent = _current["agent"]
        if agent and _current["thread"] and _current["thread"].is_alive():
            agent.stop.set()
            return True
    return False


def start(task: str, *, log: Callable[[str], None] = print,
          finished: Callable[[TaskResult], None] | None = None, **kw) -> str:
    """Start a task in the background. Returns what to say now."""
    from core import mouse_control
    if not mouse_control.is_enabled():
        return mouse_control.OFF_MESSAGE
    if is_running():
        return "I'm already doing a task. Say \"stop the task\" or press Esc to stop it first."

    def progress(n: int, text: str) -> None:
        log(f"TASK step {n}: {text}")
        _status(f"STEP {n}: {text}")

    agent = TaskAgent(task, progress=progress, **kw)

    def _run() -> None:
        result = TaskResult("failed", "The task could not start.")
        try:
            result = agent.run()
        finally:
            _status("")
            log(f"TASK {result.status.upper()} after {result.steps} actions: {result.message}")
            if finished:
                finished(result)

    thread = threading.Thread(target=_run, daemon=True, name="task-agent")
    with _current_lock:
        _current["agent"], _current["thread"] = agent, thread
    _status("STARTING TASK")
    thread.start()
    return ("Starting the task. I'll work through it step by step; press Esc or say "
            "\"stop the task\" to stop me.")


# ── Recognising a task in what the user said or pasted ────────────────────

_TASK_PREFIX = re.compile(
    r"^\s*(?:(?:hey|hi|ok|okay)\s+)?(?:ira\s*[,:;]?\s+)?(?:please\s+|can\s+you\s+|could\s+you\s+)?"
    r"(?:do|perform|carry\s+out|complete|run|execute|follow)\s+(?:this|these|the\s+following|my)\s+"
    r"(?:task|tasks|steps|instructions)(?:\s+for\s+me)?(?:\s+on\s+my\s+(?:pc|computer|laptop))?\s*[:,.\-]?\s*",
    re.IGNORECASE,
)
_NUMBERED = re.compile(r"^\s*(?:step\s*)?\d{1,2}[.)]\s+\S", re.IGNORECASE | re.MULTILINE)
_ACTION_START = re.compile(
    r"^\s*(?:step\s*)?1[.)]\s+(?:open|launch|start|go|click|in|press|type|create|run|install|close|select|find)\b",
    re.IGNORECASE | re.MULTILINE,
)
STOP_RE = re.compile(
    r"^\s*(?:(?:hey\s+)?ira\s*[,:;]?\s+)?(?:stop|cancel|abort|end|quit)\s+(?:the\s+|this\s+|that\s+)?"
    r"(?:task|steps|automation)(?:\s+(?:now|please))?\s*[.!]?\s*$",
    re.IGNORECASE,
)


_STEP_VERB = (r"(?:open|launch|start|go|click|press|type|enter|create|run|install|close|select|"
              r"find|add|copy|paste|save|upload|search|navigate|choose|set|in|then|next)")
_LINE_STEP = re.compile(r"^\s*(?:[-*•]\s*|\d{1,2}[.)]\s*)?" + _STEP_VERB + r"\b", re.IGNORECASE)
_FIRST_STEP = re.compile(r"^\s*(?:[-*•]\s*|\d{1,2}[.)]\s*)?(?:open|launch|start|go\s+to|click)\b",
                         re.IGNORECASE)


def _looks_like_steps(text: str) -> bool:
    """Pasted instructions without "do this task": several lines, the first an
    action on an app ("Open Arduino IDE and ..."), most of them commands."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 3 or not _FIRST_STEP.match(lines[0]):
        return False
    if re.search(r"\?\s*$", lines[0]) or re.match(r"^\s*(?:how|what|why|can|should|is|are)\b",
                                                   lines[0], re.IGNORECASE):
        return False
    commands = sum(1 for ln in lines if _LINE_STEP.match(ln))
    return commands >= 2 and commands * 2 >= len(lines) - 1


_TASK_SUFFIX = re.compile(
    r"[\s,.;:!-]*(?:please\s+)?(?:do|perform|complete|run)\s+(?:this|the|that)\s+ta(?:s)?k[s]?\s*[.!]*\s*$",
    re.IGNORECASE,
)


def match_task(text: str) -> str | None:
    """The task text if `text` asks IRA to carry out steps on the PC, else None."""
    text = str(text or "").strip()
    if not text:
        return None
    # "Open Gmail and write ... . Do this task" (the request first, the ask last).
    m = _TASK_SUFFIX.search(text)
    if m and m.start() > 0:
        body = text[:m.start()].strip()
        return body if len(body) >= 8 else None
    m = _TASK_PREFIX.match(text)
    if m:
        body = text[m.end():].strip()
        return body if len(body) >= 8 else None
    # A pasted numbered list whose first step is an action ("1. Open Arduino IDE ...").
    if len(_NUMBERED.findall(text)) >= 2 and _ACTION_START.search(text):
        return text
    if _looks_like_steps(text):
        return text
    return None


def is_stop_command(text: str) -> bool:
    return bool(STOP_RE.match(str(text or "")))
