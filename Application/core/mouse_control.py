"""Safe mouse control for IRA.

Every mouse action IRA takes on the user's behalf goes through this module, so
one switch can stop all of it:

  * Mouse control is OFF every time IRA starts. Only the user at the PC can turn
    it on, with the COMPUTER CONTROL button or Ctrl+Shift+M. Voice or chat can only
    turn it off, because commands also arrive from Discord, Slack and the web.
  * Turning it off releases any button IRA is holding down.
  * PyAutoGUI's failsafe stays on: slam the cursor into a corner of the main
    screen and the next action is refused, and mouse control turns itself off.

Coordinates are Windows virtual-desktop pixels, so a monitor to the left of or
above the main one has negative x / y. Named spots ("center", "top left") are
taken on the monitor the cursor is on now, and kept a few pixels away from the
corners so they never trip the failsafe by accident.
"""
from __future__ import annotations

import sys
import threading
from typing import Callable

# Named spots are inset this far from a monitor's edges.
EDGE_MARGIN = 12
# One notch of a Windows mouse wheel.
WHEEL_DELTA = 120

POSITIONS = (
    "center", "top left", "top right", "bottom left", "bottom right",
    "top", "bottom", "left", "right",
)

_lock = threading.RLock()
_enabled = False
_held_button: str | None = None
_listeners: list[Callable[[bool], None]] = []
_backend = None


class MouseControlOff(RuntimeError):
    """Raised when a mouse action is asked for while mouse control is off."""


OFF_MESSAGE = ("Computer control is off. Turn it on with the Computer control switch "
               "in IRA's right panel, or press Ctrl+Shift+M.")


# ── Backend ─────────────────────────────────────────────────────────────────

def _get_backend():
    """PyAutoGUI, imported on first use with the corner failsafe on."""
    global _backend
    with _lock:
        if _backend is None:
            import pyautogui
            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = 0.05
            _backend = pyautogui
        return _backend


def set_backend(backend) -> None:
    """Swap the mouse backend (tests pass a mock)."""
    global _backend
    with _lock:
        _backend = backend


def _is_windows() -> bool:
    return sys.platform.startswith("win")


def _is_failsafe(exc: BaseException) -> bool:
    return type(exc).__name__ == "FailSafeException"


# ── On / off ────────────────────────────────────────────────────────────────

def is_enabled() -> bool:
    with _lock:
        return _enabled


def add_listener(callback: Callable[[bool], None]) -> None:
    """callback(enabled) runs, on the caller's thread, whenever the switch flips."""
    with _lock:
        if callback not in _listeners:
            _listeners.append(callback)


def remove_listener(callback: Callable[[bool], None]) -> None:
    with _lock:
        if callback in _listeners:
            _listeners.remove(callback)


def set_enabled(on: bool) -> bool:
    """Turn mouse control on or off. Returns the new state."""
    global _enabled
    on = bool(on)
    with _lock:
        changed = on != _enabled
        _enabled = on
        if not on:
            _release_held()
        listeners = list(_listeners)
    if changed:
        for callback in listeners:
            try:
                callback(on)
            except Exception as exc:
                print(f"[Mouse] listener failed: {exc}")
    return on


def toggle() -> bool:
    return set_enabled(not is_enabled())


def _release_held() -> None:
    global _held_button
    if _held_button and _backend is not None:
        try:
            _backend.mouseUp(button=_held_button)
        except Exception:
            pass
    _held_button = None


def _require() -> None:
    if not is_enabled():
        raise MouseControlOff(OFF_MESSAGE)


# ── Screen geometry ─────────────────────────────────────────────────────────

def virtual_bounds() -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of the whole desktop, across every monitor."""
    if _is_windows():
        try:
            import ctypes
            m = ctypes.windll.user32.GetSystemMetrics
            left, top = m(76), m(77)          # SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN
            width, height = m(78), m(79)      # SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN
            if width > 0 and height > 0:
                return left, top, left + width, top + height
        except Exception:
            pass
    width, height = _get_backend().size()
    return 0, 0, int(width), int(height)


def monitor_at(x: int, y: int) -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of the monitor containing (x, y)."""
    if _is_windows():
        try:
            import ctypes
            from ctypes import wintypes

            class _MonitorInfo(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

            user32 = ctypes.windll.user32
            user32.MonitorFromPoint.restype = wintypes.HMONITOR
            user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
            handle = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)  # NEAREST
            info = _MonitorInfo()
            info.cbSize = ctypes.sizeof(_MonitorInfo)
            if handle and user32.GetMonitorInfoW(handle, ctypes.byref(info)):
                r = info.rcMonitor
                return r.left, r.top, r.right, r.bottom
        except Exception:
            pass
    width, height = _get_backend().size()
    return 0, 0, int(width), int(height)


def clamp(x: int, y: int) -> tuple[int, int]:
    left, top, right, bottom = virtual_bounds()
    return (max(left, min(int(x), right - 1)), max(top, min(int(y), bottom - 1)))


def named_point(name: str) -> tuple[int, int]:
    """Pixel position of a named spot on the monitor under the cursor."""
    name = " ".join(str(name).lower().replace("-", " ").split())
    if name not in POSITIONS:
        raise ValueError(f"Unknown screen position: {name}")
    cx, cy = position()
    left, top, right, bottom = monitor_at(cx, cy)
    m = EDGE_MARGIN
    xs = {"left": left + m, "center": (left + right) // 2, "right": right - 1 - m}
    ys = {"top": top + m, "center": (top + bottom) // 2, "bottom": bottom - 1 - m}
    parts = name.split()
    if name == "center":
        col, row = "center", "center"
    elif len(parts) == 2:
        row, col = parts
    elif name in ("top", "bottom"):
        row, col = name, "center"
    else:
        row, col = "center", name
    return xs[col], ys[row]


# ── Actions ─────────────────────────────────────────────────────────────────

def position() -> tuple[int, int]:
    x, y = _get_backend().position()
    return int(x), int(y)


def _run(action: Callable[[], str]) -> str:
    """Run one mouse action; a tripped failsafe turns mouse control off."""
    _require()
    try:
        return action()
    except MouseControlOff:
        raise
    except Exception as exc:
        if _is_failsafe(exc):
            set_enabled(False)
            return ("Failsafe triggered: the cursor hit a screen corner, so I stopped "
                    "and turned mouse control off.")
        raise


def move_to(x: int, y: int, duration: float = 0.25) -> str:
    def _do():
        tx, ty = clamp(x, y)
        _get_backend().moveTo(tx, ty, duration=duration)
        return f"Moved the mouse to {tx}, {ty}."
    return _run(_do)


def move_by(dx: int, dy: int, duration: float = 0.2) -> str:
    def _do():
        cx, cy = position()
        tx, ty = clamp(cx + int(dx), cy + int(dy))
        _get_backend().moveTo(tx, ty, duration=duration)
        return f"Moved the mouse to {tx}, {ty}."
    return _run(_do)


def click(button: str = "left", clicks: int = 1) -> str:
    button = button if button in ("left", "right", "middle") else "left"
    clicks = max(1, min(int(clicks), 3))

    def _do():
        _get_backend().click(button=button, clicks=clicks, interval=0.08)
        word = {1: "Clicked", 2: "Double-clicked", 3: "Triple-clicked"}[clicks]
        return word + ("" if button == "left" else f" the {button} button") + "."
    return _run(_do)


def scroll(direction: str = "down", amount: int = 3) -> str:
    """Scroll `amount` wheel notches up, down, left or right."""
    direction = direction if direction in ("up", "down", "left", "right") else "down"
    amount = max(1, min(int(amount), 50))

    def _do():
        backend = _get_backend()
        sign = 1 if direction in ("up", "left") else -1
        # PyAutoGUI passes the value straight to Windows, where one notch is 120.
        units = sign * amount * (WHEEL_DELTA if _is_windows() else 1)
        if direction in ("up", "down"):
            backend.scroll(units)
        elif _is_windows():
            # PyAutoGUI's hscroll is vertical on Windows; Shift+wheel scrolls sideways.
            backend.keyDown("shift")
            try:
                backend.scroll(units)
            finally:
                backend.keyUp("shift")
        else:
            backend.hscroll(-units)
        return f"Scrolled {direction} {amount}."
    return _run(_do)


def drag_to(x: int, y: int, start: tuple[int, int] | None = None,
            button: str = "left", duration: float = 0.5) -> str:
    def _do():
        backend = _get_backend()
        if start is not None:
            sx, sy = clamp(*start)
            backend.moveTo(sx, sy, duration=0.2)
        tx, ty = clamp(x, y)
        backend.dragTo(tx, ty, duration=duration, button=button)
        return f"Dragged to {tx}, {ty}."
    return _run(_do)


def hold(button: str = "left") -> str:
    """Press and keep holding a button (the start of a spoken drag)."""
    def _do():
        global _held_button
        with _lock:
            _release_held()
            _get_backend().mouseDown(button=button)
            _held_button = button
        return "Holding the mouse button. Move the mouse, then say \"drop\"."
    return _run(_do)


def release() -> str:
    def _do():
        global _held_button
        with _lock:
            button = _held_button or "left"
            _get_backend().mouseUp(button=button)
            _held_button = None
        return "Released the mouse button."
    return _run(_do)


def is_holding() -> bool:
    with _lock:
        return _held_button is not None
