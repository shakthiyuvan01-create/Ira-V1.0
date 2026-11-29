"""Screen agent: read what is on screen as named controls, and act on them.

Adapted from Mark-LVII's screen view and screen action modules (CC BY-NC 4.0, see
MARK-LVII-ATTRIBUTION.md). Windows' accessibility tree tells IRA what each button,
field and menu is called and where it is, so "click Send" clicks the control
named Send instead of a pixel position guessed from a screenshot.

Typical use: look (optionally at an app) -> click / type by the element's number
or name -> look again to confirm.
"""
from __future__ import annotations

import difflib
import threading

_last_view = None
_lock = threading.Lock()


def _focus(app: str) -> str:
    from core import screenact
    if not app:
        return ""
    act = screenact.focus_app(app)
    return "" if act.ok else f"I couldn't bring {app} to the front ({act.error or act.detail}). "


def _front_is(app: str) -> bool:
    """True when the window that has the keyboard belongs to `app`."""
    from core import appidentity, screenview
    pid = screenview.foreground_pid()
    if not pid:
        return False
    return any(match.pid == pid for match in appidentity.running(app))


def _keys_guard(app: str) -> str:
    """Keys go wherever the focus is, so make sure that is the app the user named."""
    if not app:
        return ""
    _focus(app)
    import time
    time.sleep(0.3)
    if not _front_is(app):
        return f"{app} is not the window in front, so I did not send any keys."
    return ""


def _look(app: str = ""):
    global _last_view
    from core import screenview
    note = _focus(app)
    # The first read of a window initialises Windows UI Automation and can take
    # just over a second on this PC, so give it a few seconds instead of
    # marking the window "too slow" for the rest of the session.
    screenview.forget_slow_windows()
    view = screenview.look(budget_s=4.0)
    if view.degraded and not view.elements and "could not be read" in (view.reason or ""):
        import time
        time.sleep(0.5)  # UI Automation sometimes fails once while it initialises
        view = screenview.look(budget_s=4.0)
    with _lock:
        _last_view = view
    return view, note


def _describe(view, limit: int = 45) -> str:
    if view.degraded and not view.elements:
        return f"I can't read this window: {view.reason}"
    lines = [f"Window: {view.title or '(untitled)'} ({view.app}). {len(view.elements)} controls"
             + (" (read by OCR, positions approximate)" if view.source == "ocr" else "") + ":"]
    for el in view.elements[:limit]:
        name = (el.name or el.value or "").strip().replace("\n", " ")
        if not name:
            continue
        extra = f" = {el.value[:40]!r}" if el.value and el.value != el.name else ""
        state = "" if el.enabled else " (disabled)"
        lines.append(f"{el.eid}: {el.role} {name[:60]!r}{extra}{state}")
    if len(view.elements) > limit:
        lines.append(f"... and {len(view.elements) - limit} more.")
    return "\n".join(lines)


def _find(target: str, app: str = ""):
    """An element by number (from the last look) or by name (fresh look)."""
    target = str(target or "").strip()
    with _lock:
        view = _last_view
    if target.isdigit() and view is not None:
        for el in view.elements:
            if el.eid == int(target):
                return el, view
    view, _ = _look(app)
    names = {el.eid: (el.name or el.value or "").strip().lower() for el in view.elements}
    wanted = target.lower()
    exact = [el for el in view.elements if names[el.eid] == wanted and el.enabled]
    if exact:
        return exact[0], view
    contains = [el for el in view.elements if wanted and wanted in names[el.eid] and el.enabled]
    if contains:
        return min(contains, key=lambda el: len(names[el.eid])), view
    close = difflib.get_close_matches(wanted, [n for n in names.values() if n], n=1, cutoff=0.75)
    if close:
        return next(el for el in view.elements if names[el.eid] == close[0]), view
    return None, view


def screen_agent(parameters: dict | None = None, player=None) -> str:
    from core import screenact, screenview

    p = parameters or {}
    action = (p.get("action") or "look").strip().lower()
    app = (p.get("app") or "").strip()
    target = p.get("target") or p.get("element") or ""

    ok, why = screenact.available()
    if not ok and action != "look":
        return f"I can't control the screen on this computer: {why}"
    missing = screenview.missing_packages()
    if missing:
        return "Screen reading needs these packages: " + ", ".join(missing)

    if action == "look":
        view, note = _look(app)
        return note + _describe(view)

    if action == "focus":
        act = screenact.focus_app(app or str(target))
        return str(act)

    if action in ("click", "double_click", "right_click"):
        blocked = _keys_guard(app)
        if blocked:
            return blocked.replace("send any keys", "click anything")
        el, view = _find(target, "")
        if el is None:
            return (f"I couldn't find a control called {target!r} in {view.title or view.app}. "
                    "Use action=look to see what is there.")
        clicks = 2 if action == "double_click" else 1
        button = "right" if action == "right_click" else "left"
        return str(screenact.click(el, button=button, clicks=clicks, expect_process=view.app))

    if action == "type":
        text = str(p.get("text") or "")
        if not text:
            return "What should I type?"
        el = None
        if target:
            if app:
                _focus(app)
            el, view = _find(target, "")
            if el is None:
                return f"I couldn't find a field called {target!r}. Use action=look first."
        else:
            blocked = _keys_guard(app)
            if blocked:
                return blocked
        return str(screenact.type_text(text, target=el, clear_first=bool(p.get("clear_first"))))

    if action == "press":
        blocked = _keys_guard(app)
        if blocked:
            return blocked
        return str(screenact.press(str(p.get("keys") or target or "enter")))

    if action == "scroll":
        blocked = _keys_guard(app)
        if blocked:
            return blocked
        return str(screenact.scroll(str(p.get("direction") or "down"), int(p.get("amount") or 3)))

    return "Choose one of: look, click, double_click, right_click, type, press, scroll, focus."


TOOL = {
    "name": "screen_agent",
    "description": (
        "See and operate any app on screen by its named controls (buttons, fields, menus) "
        "using Windows accessibility. action=look lists the controls of the front window "
        "(or of 'app'); then click/type/press/scroll by control number or name. "
        "Always look first and look again after acting to confirm."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "look | click | double_click | right_click | type | press | scroll | focus"},
            "app": {"type": "STRING", "description": "App to bring to the front first, e.g. 'notepad' or 'chrome'"},
            "target": {"type": "STRING", "description": "Control number from the last look, or its visible name"},
            "text": {"type": "STRING", "description": "Text to type"},
            "keys": {"type": "STRING", "description": "Keys to press, e.g. 'enter' or 'ctrl+s'"},
            "direction": {"type": "STRING", "description": "up | down | left | right"},
            "amount": {"type": "NUMBER", "description": "Scroll notches"},
        },
        "required": ["action"],
    },
    "handler": screen_agent,
}
