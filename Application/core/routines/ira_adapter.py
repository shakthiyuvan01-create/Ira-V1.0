"""IRA host adapter for the Mark LVII routine engine."""
from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path

_lock = threading.RLock()
_engine = None
_app = None
_BASE = Path(__file__).resolve().parents[2]


class _Host:
    def __init__(self, app):
        self.app = app

    def ready(self):
        return bool(getattr(self.app, "_routine_ready", False))

    def idle_seconds(self):
        return max(0.0, time.monotonic() - getattr(self.app, "_last_user_speech", time.monotonic()))

    def say(self, text):
        self.app.speak(str(text))

    def prompt(self, text):
        self.app._on_text_command(str(text))

    def start_task(self, text, agent="general", minutes=10, deliver="voice"):
        from core.tasks import desktop as tasks

        app = self.app
        task = tasks.ensure(app).start(str(text), agent=agent, minutes=minutes, deliver=deliver,
                                       origin="routine")
        app.ui.write_log(f"SYS: Routine started background task {task['id']}.")
        return task["id"]

    def builtin(self, name, options):
        loop = getattr(self.app, "_loop", None)
        if not loop or loop.is_closed():
            raise RuntimeError("IRA's event loop is not available")
        asyncio.run_coroutine_threadsafe(self.app._run_routine_builtin(name, options), loop)

    def log(self, text):
        self.app.ui.write_log(str(text))


def _seed(eng):
    if eng.seeded:
        return
    from core.config_manager import get_brief_enabled

    defaults = (
        ("Opening briefing", "briefing", {"type": "startup"}, False,
         {"news": True, "news_topic": "top world news today", "extra": ""}),
        ("Check-in", "checkin", {"type": "idle", "minutes": 15, "cooldown": 20}, True, {}),
        ("News watch", "news_watch", {"type": "time", "rule": {
            "type": "interval", "minutes": 30, "start": "00:00", "end": "23:59"}}, True, {}),
    )
    for title, builtin, trigger, quiet, options in defaults:
        if eng.find_builtin(builtin) is None:
            enabled = bool(get_brief_enabled()) if builtin == "briefing" else True
            eng.add(name=title, kind="builtin", builtin=builtin, trigger=trigger,
                    system=True, quiet=quiet, enabled=enabled, options=options)
    eng.mark_seeded()


def attach(app):
    global _engine, _app
    with _lock:
        _app = app
        if _engine is None:
            from core.routines.engine import RoutineEngine

            path = _BASE / "Data" / "Ready Plugins" / "routines.json"
            _engine = RoutineEngine(path, _Host(app), log=app.ui.write_log, autostart=False)
            _seed(_engine)
            _engine.start()
        else:
            _engine.host = _Host(app)
        return _engine


def engine():
    return _engine


def session_started(awake=True):
    if _engine:
        _engine.session_started(awake=awake)


def set_brief_enabled(enabled):
    eng = _engine
    routine = eng.find_builtin("briefing") if eng else None
    if routine:
        eng.update(routine["id"], enabled=bool(enabled))
