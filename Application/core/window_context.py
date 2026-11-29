"""Foreground window context for IRA (Windows).

Adapted from the owner's Brahma Sol window-context module. Lets IRA know which
app and window the user is looking at, so commands like "close this" or
"summarize what I'm reading" resolve to the right target.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Any, Dict

_user32 = ctypes.windll.user32 if sys.platform == "win32" else None


class _RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


def foreground_window() -> Dict[str, Any]:
    """Title, process name, pid and bounds of the active window ({} if unknown)."""
    if not _user32:
        return {}
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return {}
        length = _user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        rect = _RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(rect))
        process = ""
        try:
            import psutil
            process = psutil.Process(pid.value).name()
        except Exception:
            pass
        return {
            "title": buf.value.strip(),
            "process": process,
            "pid": pid.value,
            "bbox": (rect.left, rect.top, rect.right, rect.bottom),
        }
    except Exception:
        return {}


def describe_foreground() -> str:
    """One line for the system prompt, or "" when nothing useful is known."""
    info = foreground_window()
    title, process = info.get("title", ""), info.get("process", "")
    if not title and not process:
        return ""
    return f"The user's active window: \"{title[:120]}\"" + (f" ({process})" if process else "") + "."


def capture_foreground_jpeg() -> bytes | None:
    """JPEG of just the active window, or None."""
    bbox = foreground_window().get("bbox")
    if not bbox or bbox[2] - bbox[0] < 10 or bbox[3] - bbox[1] < 10:
        return None
    try:
        import io
        from PIL import ImageGrab
        image = ImageGrab.grab(bbox=bbox, all_screens=True)
        out = io.BytesIO()
        image.convert("RGB").save(out, format="JPEG", quality=85)
        return out.getvalue()
    except Exception:
        return None
