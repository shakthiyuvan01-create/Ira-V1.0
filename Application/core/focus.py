"""
core/focus.py — focus mode: a timed block of work with a friendly nudge.

"IRA, focus on the report for 45 minutes." Every CHECK_SECONDS IRA glances at
the window in front (title and program only, from core/window_context.py;
no screenshot). When the user has been on something distracting for two
checks in a row (video sites, social media, games), IRA nudges them once, out
loud: "Still on YouTube; the report's waiting." It nudges again only after
NUDGE_GAP seconds. When the time is up IRA says how it went.

Nothing is blocked or closed: it's a reminder, not a jailer. A site the goal
itself names ("focus on editing my YouTube video") never counts as a
distraction. Glances stay in memory and are gone when the session ends.

Idea credit: focus mode follows Jarvis by Eric Tech
(github.com/EricTechPro/jarvis), based on Roamies by Ken Kai. Independent
Python implementation; no code was copied.
"""

from __future__ import annotations

import random
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

CHECK_SECONDS = 60
NUDGE_GAP = 300
MAX_MINUTES = 240

DISTRACTIONS = {
    "youtube": "YouTube", "netflix": "Netflix", "prime video": "Prime Video", "hotstar": "Hotstar",
    "instagram": "Instagram", "facebook": "Facebook", "twitter": "X", " / x": "X", "reddit": "Reddit",
    "tiktok": "TikTok", "twitch": "Twitch", "9gag": "9GAG", "whatsapp": "WhatsApp", "telegram": "Telegram",
    "discord": "Discord", "snapchat": "Snapchat", "pinterest": "Pinterest", "cricbuzz": "Cricbuzz",
    "steam": "Steam", "epic games": "Epic Games", "valorant": "Valorant", "minecraft": "Minecraft",
    "roblox": "Roblox", "fortnite": "Fortnite", "league of legends": "League of Legends",
    "spotify": None,  # music while working is fine
}
_PROCESS_GAMES = {"steam", "epicgameslauncher", "valorant", "minecraft", "robloxplayerbeta", "fortniteclient-win64-shipping",
                  "leagueclient", "gta5", "cs2", "dota2"}


def distraction(title: str, process: str, goal: str = "") -> Optional[str]:
    """The distracting thing's name, or None."""
    hay = f" {title} ".lower()
    proc = re.sub(r"\.exe$", "", (process or "").lower())
    goal_l = (goal or "").lower()
    if proc in _PROCESS_GAMES and proc not in goal_l:
        return proc.capitalize()
    for key, name in DISTRACTIONS.items():
        if name and key in hay and key.strip(" /") not in goal_l and name.lower() not in goal_l:
            return name
    return None


@dataclass
class Session:
    goal: str
    minutes: int
    started: float
    ends: float
    checks: int = 0
    off_task: int = 0
    nudges: int = 0
    streak: int = 0
    last_nudge: float = float("-inf")
    seen: dict = field(default_factory=dict)


_session: Optional[Session] = None
_stop = threading.Event()
_thread: Optional[threading.Thread] = None
_lock = threading.Lock()


def _nudge_line(what: str, goal: str) -> str:
    task = goal or "your focus block"
    return random.choice([
        f"Hey, that's {what}. Back to {task}?",
        f"Little nudge: you're on {what}, and {task} is waiting.",
        f"{what} will still be there later. Let's get back to {task}.",
    ])


def summary(s: Session, now: Optional[float] = None) -> str:
    now = now or time.time()
    spent = max(1, round((min(now, s.ends) - s.started) / 60))
    if s.checks == 0:
        return f"Focus block over: {spent} minute(s)."
    focused = round(100 * (s.checks - s.off_task) / s.checks)
    top = max(s.seen.items(), key=lambda kv: kv[1])[0] if s.seen else ""
    tail = f" Most of the drifting was to {top}." if top and s.off_task else ""
    return f"Focus block done: {spent} minute(s), on task about {focused}% of the time.{tail}"


def tick(s: Session, info: dict, now: float) -> Optional[str]:
    """One glance. Returns a nudge to say, or None. Pure, for tests."""
    s.checks += 1
    what = distraction(info.get("title", ""), info.get("process", ""), s.goal)
    if not what:
        s.streak = 0
        return None
    s.off_task += 1
    s.streak += 1
    s.seen[what] = s.seen.get(what, 0) + 1
    if s.streak >= 2 and now - s.last_nudge >= NUDGE_GAP:
        s.last_nudge = now
        s.nudges += 1
        return _nudge_line(what, s.goal)
    return None


def _run(speak: Callable[[str], None], glance: Callable[[], dict]):
    while not _stop.wait(CHECK_SECONDS):
        with _lock:
            s = _session
        if s is None:
            return
        now = time.time()
        if now >= s.ends:
            break
        try:
            line = tick(s, glance() or {}, now)
        except Exception as e:
            print(f"[Focus] glance failed: {e}")
            line = None
        if line:
            try:
                speak(line)
            except Exception:
                pass
    with _lock:
        s = _session
    if s is not None and not _stop.is_set():
        try:
            speak(summary(s))
        except Exception:
            pass
        _end()


def _end() -> Optional[Session]:
    global _session
    with _lock:
        s, _session = _session, None
    return s


def start(minutes: int, goal: str, speak: Callable[[str], None], glance: Optional[Callable[[], dict]] = None) -> str:
    global _session, _thread
    minutes = max(1, min(int(minutes or 25), MAX_MINUTES))
    if glance is None:
        from core.window_context import foreground_window as glance
    stop()
    now = time.time()
    with _lock:
        _session = Session(goal=(goal or "").strip()[:80], minutes=minutes, started=now, ends=now + minutes * 60)
    _stop.clear()
    _thread = threading.Thread(target=_run, args=(speak, glance), daemon=True, name="FocusMode")
    _thread.start()
    end_clock = time.strftime("%I:%M %p", time.localtime(now + minutes * 60)).lstrip("0")
    what = f" on {goal.strip()}" if goal and goal.strip() else ""
    return f"Focus mode on{what} for {minutes} minutes, until {end_clock}. I'll nudge you if you drift."


def stop() -> str:
    _stop.set()
    s = _end()
    return summary(s) if s else "Focus mode wasn't on."


def status() -> str:
    with _lock:
        s = _session
    if not s:
        return "Focus mode is off."
    left = max(0, round((s.ends - time.time()) / 60))
    return f"Focusing{(' on ' + s.goal) if s.goal else ''}: {left} minute(s) left, {s.nudges} nudge(s) so far."


def focus_tool(parameters: dict | None = None, player=None, speak: Optional[Callable[[str], None]] = None, **_) -> str:
    params = parameters or {}
    action = str(params.get("action") or "start").strip().lower()
    if action == "start":
        if speak is None:
            def speak(text):
                if player is not None:
                    player.write_log(f"IRA: {text}")
        return start(int(params.get("minutes") or 25), str(params.get("goal") or ""), speak)
    if action == "stop":
        return stop()
    return status()


TOOL = {
    "name": "focus",
    "description": (
        "Focus mode: a timed work block. action=start (minutes, default 25; goal, e.g. 'the report') "
        "when the user says 'focus for 45 minutes', 'pomodoro', 'keep me on track'. IRA glances at the "
        "window in front once a minute and nudges out loud if they drift to video, social or games. "
        "action=stop ends it early with a summary; action=status says how long is left."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "start | stop | status"},
            "minutes": {"type": "NUMBER", "description": "start: length in minutes (1-240)"},
            "goal": {"type": "STRING", "description": "start: what the user is working on"},
        },
        "required": ["action"],
    },
    "handler": focus_tool,
}
