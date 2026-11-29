"""Task agent: carry out a multi-step job on the PC, one look-and-act step at a time.

    "Do this task: 1. Open Arduino IDE and go to File > Preferences. 2. ..."

Each turn the agent
  1. reads the front window's named controls (Windows UI Automation, via
     core/screenview) and takes a screenshot of that monitor,
  2. sends both, with the task and what it has done so far, to the vision model
     (core/vision: Gemini first, then the other configured providers),
  3. gets back exactly one action as JSON, and
  4. runs it through core/screenact, which never clicks or types into IRA's own
     window and keeps PyAutoGUI's corner failsafe on.
It repeats until the model says the task is done, needs the user, or gives up.

Safety
  * Nothing runs unless COMPUTER CONTROL (core/mouse_control) is on; switching it
    off stops the task before its next action.
  * Esc (held for a moment) stops the task, as do "stop the task" and the
    screen-corner failsafe.
  * At most MAX_STEPS actions per task. Files are only created or read inside the
    user's home folder.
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
MAX_IMAGE_SIDE = 1280
MAX_PASTE_BYTES = 400_000
_STEP_PAUSE_S = 0.6

ACTIONS_HELP = """\
Reply with ONE JSON object and nothing else. Choose one action:
{"action":"launch","app":"Arduino IDE"}                      start a program (by its Start-menu name)
{"action":"focus","app":"arduino"}                            bring a running program to the front
{"action":"click","element":12}                               click a control by its number in the list
{"action":"click","x":640,"y":300}                            click a point in the SCREENSHOT's pixels (only when the control is not in the list)
   optional for click: "button":"right", "clicks":2
{"action":"type","text":"C:\\\\Users\\\\me\\\\Projects","element":7,"clear":true}   type into a field (element optional = the focused field)
{"action":"press","keys":"enter"}                             a key or chord: enter, esc, tab, ctrl+a, ctrl+v, alt+f4, ctrl+shift+n
{"action":"scroll","direction":"down","amount":5}            scroll where the mouse is (or "element":N to scroll that list)
{"action":"wait","seconds":3}                                 let something load (max 15)
{"action":"create_folder","path":"C:\\\\Users\\\\me\\\\ArduinoProjects"}   make a folder (and parents) inside the user's home folder
{"action":"find_file","name":"smart_village.ino"}             search the user's folders for a file; the paths come back next turn
{"action":"paste_file","path":"C:\\\\...\\\\smart_village.ino"}   put a text file's whole content on the clipboard and press Ctrl+V into the focused place
{"action":"ask_user","question":"..."}                        stop and ask the user (something only a person can do or decide)
{"action":"done","summary":"..."}                             every step of the task is finished
{"action":"fail","reason":"..."}                              it cannot be done
Add "step":"<which numbered step you are on>" and "note":"<why, in a few words>" to every action.
"""

PROMPT = """You are IRA's computer-use agent, operating the user's Windows PC to finish a task.

TASK (follow the steps in order):
{task}

WHAT YOU HAVE DONE SO FAR (oldest first):
{history}

THE SCREEN NOW
Front window: {title} ({app}) on a {width}x{height} screenshot (attached).
Named controls in that window, as "number: role 'name'":
{elements}
{extra}
RULES
- One action per reply. After each action you get a fresh screenshot, so check that the
  previous action worked before moving on; if it did not, try another way.
- Prefer clicking controls by their number. Use x/y only for things not in the list, measured
  on the screenshot.
- Menus: click the menu name (e.g. "File"), then the item on the next turn.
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
    view = screenview.look(budget_s=3.0)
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
    obs = Observation(app=view.app, title=view.title, elements_text=text, elements=elements)
    try:
        image, monitor, px = screenview.capture(screenview.monitor_rect(view))
        image = image.convert("RGB")
        ratio = min(1.0, MAX_IMAGE_SIDE / float(max(image.size)))
        if ratio < 1.0:
            image = image.resize((int(image.width * ratio), int(image.height * ratio)))
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=80)
        obs.image_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        obs.width, obs.height = image.size
        obs.origin = (float(monitor["left"]), float(monitor["top"]))
        obs.scale = 1.0 / (px * ratio)
    except Exception as exc:
        print(f"[TaskAgent] screenshot failed: {exc}")
    return obs


def ask_model(prompt: str, image_b64: str) -> str:
    from core import vision
    return vision.describe(prompt, image_b64, "image/jpeg")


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

def parse_action(reply: str) -> dict:
    """The first JSON object in a model reply."""
    text = str(reply or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(text[start:i + 1])
                        if isinstance(obj, dict) and obj.get("action"):
                            return obj
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    raise ValueError(f"no action in the model's reply: {text[:160]!r}")


class TaskAgent:
    def __init__(self, task: str, *,
                 observe: Callable[[], Observation] = observe_screen,
                 decide: Callable[[str, str], str] = ask_model,
                 act=None,
                 launch: Callable[[str], str] = _launch,
                 progress: Callable[[int, str], None] | None = None,
                 stop: threading.Event | None = None,
                 max_steps: int = MAX_STEPS,
                 pause: float = _STEP_PAUSE_S,
                 watch_esc: bool = True,
                 retry_waits: tuple[float, ...] = (3, 6, 12, 24, 30)):
        self.task = task.strip()
        self.observe = observe
        self.decide = decide
        self.launch = launch
        self.progress = progress or (lambda n, text: None)
        self.stop = stop or threading.Event()
        self.max_steps = max_steps
        self.pause = pause
        self.watch_esc = watch_esc
        self.retry_waits = tuple(retry_waits)
        self.history: list[str] = []
        self.extra = ""
        if act is None:
            from core import screenact
            act = screenact
        self.act = act
        self._esc: _EscWatcher | None = None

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

    def _point(self, obs: Observation, action: dict):
        from core.screenact import Point
        x = obs.origin[0] + float(action["x"]) * obs.scale
        y = obs.origin[1] + float(action["y"]) * obs.scale
        return Point(int(round(x)), int(round(y)), origin="vision", label=str(action.get("note", "")))

    def _target(self, obs: Observation, action: dict):
        if action.get("element") is not None:
            try:
                el = obs.elements.get(int(action["element"]))
            except (TypeError, ValueError):
                el = None
            if el is None:
                raise ValueError(f"there is no control number {action['element']} on screen now")
            return el
        if action.get("x") is not None and action.get("y") is not None:
            return self._point(obs, action)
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
        if kind == "launch":
            result = self.launch(str(action.get("app", "")))
            self._sleep(2.0)
            return result
        if kind == "focus":
            return str(self.act.focus_app(str(action.get("app", ""))))
        if kind == "click":
            target = self._target(obs, action)
            if target is None:
                raise ValueError("click needs an element number or x/y")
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

    # -- the loop --
    def run(self) -> TaskResult:
        from core import mouse_control
        if not mouse_control.is_enabled():
            return TaskResult("off", mouse_control.OFF_MESSAGE)
        if self.watch_esc:
            self._esc = _EscWatcher(self.stop)
            self._esc.start()
        steps = 0
        failures = 0
        busy = 0
        try:
            while steps < self.max_steps:
                self._check()
                obs = self.observe()
                self._check()
                prompt = PROMPT.format(
                    task=self.task,
                    history="\n".join(self.history[-25:]) or "(nothing yet)",
                    title=obs.title or "(untitled)", app=obs.app or "?",
                    width=obs.width, height=obs.height,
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
                    reply = self.decide(prompt, obs.image_b64)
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
                    action = parse_action(reply)
                except Exception as exc:
                    failures += 1
                    self.history.append(f"(your last reply had no usable JSON action: {str(exc)[:100]})")
                    if failures >= 3:
                        return TaskResult("failed", f"The AI stopped answering usefully: {exc}",
                                          steps, self.history)
                    continue
                failures = 0
                kind = str(action.get("action", "")).lower()
                label = describe_action(action)
                if action.get("element") is not None:
                    try:
                        el = obs.elements.get(int(action["element"]))
                        if el is not None:
                            name = el if isinstance(el, str) else (el.name or el.value or "")
                            label = label.replace(f"control {action['element']}",
                                                  f"control {action['element']} {str(name)[:40]!r}", 1)
                    except (TypeError, ValueError):
                        pass
                if kind == "done":
                    return TaskResult("done", str(action.get("summary") or "Task finished."),
                                      steps, self.history)
                if kind == "ask_user":
                    return TaskResult("asked", str(action.get("question") or "I need your help to continue."),
                                      steps, self.history)
                if kind == "fail":
                    return TaskResult("failed", str(action.get("reason") or "I couldn't finish the task."),
                                      steps, self.history)
                steps += 1
                self.progress(steps, label)
                self._check()
                try:
                    outcome = self.execute(action, obs)
                except TaskStopped:
                    raise
                except Exception as exc:
                    outcome = f"FAILED: {exc}"
                self.history.append(f"{steps}. {label} -> {str(outcome)[:200]}")
                if mouse_control.OFF_MESSAGE[:24] in str(outcome):
                    raise TaskStopped("off")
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
        what = f"control {action['element']}" if action.get("element") is not None \
            else f"({action.get('x')}, {action.get('y')})"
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


def match_task(text: str) -> str | None:
    """The task text if `text` asks IRA to carry out steps on the PC, else None."""
    text = str(text or "").strip()
    if not text:
        return None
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
