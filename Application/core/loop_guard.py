"""
core/loop_guard.py — stop IRA from calling the same tool over and over.

Voice models sometimes get stuck: the same screen_click every second, or
open_app → close → open_app. Each call costs time, and some of them change
things. Before a tool runs, main.py asks `check(name, args)`; after it runs,
`record(name, args, result)`. When the same call (same tool, same arguments)
has already run REPEAT_LIMIT times in WINDOW seconds, or two calls keep
alternating, the guard returns a sentence telling the model to stop and talk
to the user instead, and the call is skipped.

Every outcome is also kept in a short in-memory log (`recent()`), which the
diagnostics report can include.

Idea credit: the per-call outcome log and loop stop follow Jarvis by Eric
Tech (github.com/EricTechPro/jarvis), based on Roamies by Ken Kai.
Independent Python implementation; no code was copied.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import deque
from typing import Optional

WINDOW = 90.0
REPEAT_LIMIT = 3          # the 4th identical call within WINDOW is stopped
PINGPONG_LIMIT = 3        # A,B,A,B,A,B → the next one is stopped
# Tools that are naturally called many times in a row with the same args.
EXEMPT = {"memory", "save_memory", "session_search", "system_status", "computer_control:wait",
          "computer_control:scroll", "computer_control:press", "volume_control", "screen_ink:clear"}

_log: deque = deque(maxlen=200)
_lock = threading.Lock()


def _key(name: str, args: dict) -> str:
    try:
        blob = json.dumps(args or {}, sort_keys=True, default=str)
    except Exception:
        blob = str(args)
    return name + ":" + hashlib.sha1(blob.encode("utf-8", "replace")).hexdigest()[:12]


def _exempt(name: str, args: dict) -> bool:
    action = str((args or {}).get("action") or "").lower()
    return name in EXEMPT or f"{name}:{action}" in EXEMPT


def check(name: str, args: dict, now: Optional[float] = None) -> Optional[str]:
    """None when the call may run, else the message to return instead."""
    if _exempt(name, args):
        return None
    now = time.monotonic() if now is None else now
    key = _key(name, args)
    with _lock:
        recent = [e for e in _log if now - e["t"] <= WINDOW]
    same = sum(1 for e in recent if e["key"] == key)
    if same >= REPEAT_LIMIT:
        return (f"[LOOP_STOPPED] {name} was already called {same} times with exactly these arguments in the "
                "last minute or so, so it was not run again. Stop retrying. Tell the user in one short "
                "sentence what you tried and ask how they'd like to continue.")
    keys = [e["key"] for e in recent][-(PINGPONG_LIMIT * 2):]
    if len(keys) == PINGPONG_LIMIT * 2 and len(set(keys)) == 2 and key == keys[-2] and all(
            keys[i] != keys[i + 1] for i in range(len(keys) - 1)):
        return ("[LOOP_STOPPED] You keep switching back and forth between the same two tool calls, so this one "
                "was not run. Stop and ask the user how to continue.")
    return None


def record(name: str, args: dict, result: str = "", now: Optional[float] = None) -> None:
    now = time.monotonic() if now is None else now
    text = str(result or "")
    ok = not any(w in text.lower()[:80] for w in ("error", "failed", "couldn't", "could not", "[loop_stopped]"))
    with _lock:
        _log.append({"t": now, "wall": time.time(), "key": _key(name, args), "name": name, "ok": ok,
                     "action": str((args or {}).get("action") or "")[:30]})


def recent(limit: int = 40) -> list[str]:
    with _lock:
        items = list(_log)[-limit:]
    return [f"{time.strftime('%H:%M:%S', time.localtime(e['wall']))} {e['name']}"
            f"{('/' + e['action']) if e['action'] else ''} {'ok' if e['ok'] else 'NOT OK'}" for e in items]


def reset() -> None:
    with _lock:
        _log.clear()
