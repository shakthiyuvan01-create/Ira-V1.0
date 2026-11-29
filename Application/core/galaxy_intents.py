"""Instant voice commands for the IRA Knowledge Galaxy.

"open knowledge galaxy", "ask my notes <question>", "remember that <fact>",
"butler mode on" are parsed here so they skip the language model. After the
galaxy's mic button is pressed (or text is typed in its input bar), the next
utterance is treated as a question to the notes.
"""
from __future__ import annotations

import re
import threading
import time

_focus_until = 0.0
_focus_lock = threading.Lock()

_GALAXY = r"(?:knowledge\s+galaxy|notes?\s+galaxy|galaxy(?:\s+of\s+(?:my\s+)?notes)?|second\s+brain)"
OPEN_RE = re.compile(
    rf"^(?:open|start|launch|show)\s+(?:up\s+)?(?:the\s+|my\s+)?{_GALAXY}"
    r"(?:\s+(?:from|for|at|in|on)\s+(?P<path>.+))?$"
    r"|^show\s+(?:me\s+)?my\s+notes\s+(?:in|as\s+a)\s+(?:3d|galaxy)$"
    rf"|^{_GALAXY}$",
    re.IGNORECASE,
)
CLOSE_RE = re.compile(rf"^(?:close|exit|hide)\s+(?:the\s+|my\s+)?{_GALAXY}$", re.IGNORECASE)
ASK_RE = re.compile(
    r"^(?:ask|query|check|search)\s+(?:my|the)\s+(?:notes|galaxy|knowledge(?:\s+galaxy)?|second\s+brain)"
    r"(?:\s+(?:for|about|whether|if))?\s*[,:]?\s+(?P<q>.+)$"
    r"|^(?:what\s+do|do)\s+my\s+notes\s+say\s+(?:about\s+)?(?P<q2>.+)$",
    re.IGNORECASE,
)
REMEMBER_RE = re.compile(r"^remember\s+that\s+(?P<fact>.+)$", re.IGNORECASE)
BUTLER_RE = re.compile(
    r"^(?:(?:turn|switch)\s+(?P<a>on|off)\s+butler\s+mode"
    r"|butler\s+mode\s+(?P<b>on|off)"
    r"|(?P<c>enable|disable|activate|deactivate|start|stop)\s+butler\s+mode"
    r"|(?:turn|switch)\s+butler\s+mode\s+(?P<d>on|off))$",
    re.IGNORECASE,
)
RESCAN_RE = re.compile(rf"^(?:rescan|refresh|reindex|re-index|reload|update)\s+(?:the\s+|my\s+)?(?:notes|{_GALAXY})$",
                       re.IGNORECASE)
FOLDER_RE = re.compile(r"^(?:use|set)\s+(?:my\s+)?notes\s+folder\s+(?:to\s+|as\s+)?(?P<path>.+)$", re.IGNORECASE)


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    text = re.sub(r"^(?:(?:hey|hi|ok|okay)\s+)?ira\s*[,:;]?\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(?:please|can you|could you)\s+", "", text, flags=re.IGNORECASE)
    return text.strip()


def _bare(text: str) -> str:
    return re.sub(r"\s+(?:please|now|for me)$", "", text.rstrip(".!?"), flags=re.IGNORECASE).strip()


def set_focus(seconds: float = 20.0) -> None:
    """The next utterance within `seconds` goes to the notes."""
    global _focus_until
    with _focus_lock:
        _focus_until = time.monotonic() + seconds


def clear_focus() -> None:
    global _focus_until
    with _focus_lock:
        _focus_until = 0.0


def take_focus() -> bool:
    global _focus_until
    with _focus_lock:
        focused = time.monotonic() < _focus_until
        _focus_until = 0.0
        return focused


def has_focus() -> bool:
    with _focus_lock:
        return time.monotonic() < _focus_until


def match(text: str, galaxy_open: bool = False, focused: bool = False) -> dict | None:
    """knowledge_galaxy parameters for a galaxy command, or None."""
    t = _clean(text)
    if not t:
        return None
    bare = _bare(t)
    m = OPEN_RE.match(bare)
    if m:
        params = {"action": "open"}
        if m.group("path"):
            params["path"] = m.group("path").strip().strip('"')
        return params
    if CLOSE_RE.match(bare):
        return {"action": "close"}
    m = BUTLER_RE.match(bare)
    if m:
        word = (m.group("a") or m.group("b") or m.group("c") or m.group("d")).lower()
        return {"action": "butler", "on": word in ("on", "enable", "activate", "start")}
    m = ASK_RE.match(t)
    if m:
        return {"action": "ask", "question": (m.group("q") or m.group("q2")).strip()}
    m = FOLDER_RE.match(bare)
    if m:
        return {"action": "folder", "path": m.group("path").strip().strip('"')}
    if galaxy_open or focused:
        m = REMEMBER_RE.match(t)
        if m:
            return {"action": "remember", "text": m.group("fact").strip()}
        if RESCAN_RE.match(bare):
            return {"action": "rescan"}
    if focused:
        return {"action": "ask", "question": t}
    return None
