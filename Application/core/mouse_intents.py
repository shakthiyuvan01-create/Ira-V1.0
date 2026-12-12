"""Instant voice commands for mouse control.

  "mouse control off" (switching it ON is only possible at the PC: button or Ctrl+Shift+M)
  "move the mouse to the center" / "move cursor to top left" / "move mouse to 800 450"
  "move the mouse left 200" / "nudge the cursor up a bit"
  "click", "right click", "double click", "middle click", "click the center"
  "scroll down", "scroll up 10", "scroll right"
  "drag to the center", "drag from top left to 900 500"
  "start dragging" ... "move mouse to ..." ... "drop"
  "where is the mouse"

match() only parses; handle() runs the action through core.mouse_control,
which refuses everything while mouse control is switched off.
"""
from __future__ import annotations

import re

from core import mouse_control

_MOUSE = r"(?:the\s+|my\s+)?(?:mouse(?:\s+(?:pointer|cursor))?|cursor|pointer)"
_NUM = r"-?\d{1,5}"
_WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "twenty": 20, "fifty": 50, "hundred": 100,
    "a hundred": 100, "one hundred": 100, "two hundred": 200, "five hundred": 500,
}
_FUZZY = {"a bit": "small", "a little": "small", "a little bit": "small", "slightly": "small",
          "a lot": "large", "a lot more": "large", "way": "large", "all the way": "large"}
_MOVE_STEP = {"small": 40, "default": 100, "large": 400}
_SCROLL_STEP = {"small": 1, "default": 3, "large": 10}
_AMOUNT = (r"(?:by\s+)?(?P<n>\d{1,5}|" + "|".join(sorted(map(re.escape, _WORD_NUMBERS), key=len, reverse=True))
           + r"|" + "|".join(sorted(map(re.escape, _FUZZY), key=len, reverse=True)) + r")")

_POSITION_WORDS = {
    "center": "center", "centre": "center", "middle": "center",
    "top left": "top left", "upper left": "top left", "top right": "top right",
    "upper right": "top right", "bottom left": "bottom left", "lower left": "bottom left",
    "bottom right": "bottom right", "lower right": "bottom right",
    "top": "top", "bottom": "bottom", "left": "left", "right": "right",
    "left side": "left", "right side": "right", "top edge": "top", "bottom edge": "bottom",
}
_POSITION = r"(?P<@G@>" + "|".join(sorted(map(re.escape, _POSITION_WORDS), key=len, reverse=True)) \
    + r")(?:\s+corner)?(?:\s+of\s+(?:the\s+|my\s+)?(?:screen|monitor|display))?"
_COORDS = (r"(?:x\s*[=:]?\s*)?(?P<@G@x>" + _NUM + r")\s*(?:,|\s+and\s+|\s+by\s+|\s+)\s*"
           r"(?:y\s*[=:]?\s*)?(?P<@G@y>" + _NUM + r")")


def _target(group: str) -> str:
    """A target that is a named spot, coordinates, or "here"."""
    return (r"(?:(?:the\s+)?" + _POSITION.replace("@G@", group + "pos") + r"|" + _COORDS.replace("@G@", group)
            + r"|(?P<" + group + r"here>here|this\s+spot|where\s+(?:it|the\s+mouse)\s+is))")


TOGGLE_RE = re.compile(
    r"^(?:(?:turn|switch)\s+(?P<a>on|off)\s+(?:the\s+)?mouse\s+control"
    r"|mouse\s+control\s+(?P<b>on|off)"
    r"|(?P<c>enable|disable|activate|deactivate|start|stop|allow|block)\s+(?:the\s+)?mouse\s+control"
    r"|(?:turn|switch)\s+(?:the\s+)?mouse\s+control\s+(?P<d>on|off)"
    r"|(?P<e>let\s+go\s+of|give\s+(?:me\s+)?back|take\s+control\s+of|control)\s+(?:the\s+|my\s+)?mouse)$",
    re.IGNORECASE,
)
WHERE_RE = re.compile(
    rf"^(?:where(?:'s|\s+is)\s+{_MOUSE}|(?:get\s+|what(?:'s|\s+is)\s+)?(?:the\s+)?(?:mouse|cursor)\s+position)$",
    re.IGNORECASE,
)
MOVE_TO_RE = re.compile(
    rf"^(?:move|put|take|bring|send|place|set)\s+{_MOUSE}\s+(?:to|at|on|over)\s+" + _target("to") + "$",
    re.IGNORECASE,
)
MOVE_BY_RE = re.compile(
    rf"^(?:move|nudge|shift|push)\s+{_MOUSE}\s+(?P<dir>up|down|left|right)(?:\s+{_AMOUNT})?(?:\s+pixels?)?$"
    rf"|^(?:move|nudge|shift|push)\s+{_MOUSE}\s+{_AMOUNT.replace('<n>', '<n2>')}(?:\s+pixels?)?\s+(?:to\s+the\s+)?(?P<dir2>up|down|left|right)$",
    re.IGNORECASE,
)
CLICK_RE = re.compile(
    r"^(?P<kind>left|right|middle|double|triple)?[\s-]*click(?:\s+(?:the\s+)?(?:mouse|button|it|here|that))?"
    r"(?:\s+(?:at|on)\s+" + _target("at") + r"|\s+the\s+" + _POSITION.replace("@G@", "atpos2") + r")?$"
    r"|^(?:click|press)\s+(?:the\s+)?(?P<kind2>left|right|middle)\s+(?:mouse\s+)?button$",
    re.IGNORECASE,
)
SCROLL_RE = re.compile(
    rf"^scroll\s+(?:the\s+(?:page|screen|window)\s+|{_MOUSE}\s+)?(?P<dir>up|down|left|right)"
    rf"(?:\s+{_AMOUNT})?(?:\s+(?:times|clicks|notches|lines|steps))?$",
    re.IGNORECASE,
)
DRAG_RE = re.compile(
    r"^(?:drag|move\s+and\s+drop|drag\s+and\s+drop)(?:\s+(?:it|this|that|the\s+mouse))?"
    r"(?:\s+from\s+" + _target("from") + r")?\s+(?:to|onto|into|over\s+to)\s+" + _target("to") + "$",
    re.IGNORECASE,
)
HOLD_RE = re.compile(
    r"^(?:start\s+(?:a\s+)?drag(?:ging)?(?:\s+(?:from\s+)?here)?|begin\s+(?:a\s+)?drag"
    r"|(?:press\s+and\s+)?hold(?:\s+down)?\s+(?:the\s+)?(?:mouse|click|left\s+(?:mouse\s+)?button|mouse\s+button)"
    r"|mouse\s+down|grab\s+(?:it|this|that))$",
    re.IGNORECASE,
)
RELEASE_RE = re.compile(
    r"^(?:drop(?:\s+it)?(?:\s+here|\s+there)?|release\s+(?:the\s+)?(?:mouse|click|button|mouse\s+button)"
    r"|let\s+go|mouse\s+up|stop\s+dragging|end\s+(?:the\s+)?drag)$",
    re.IGNORECASE,
)


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    text = re.sub(r"^(?:(?:hey|hi|ok|okay)\s+)?ira\s*[,:;]?\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(?:please|can you|could you|would you)\s+", "", text, flags=re.IGNORECASE)
    return text.strip()


def _bare(text: str) -> str:
    text = re.sub(r"[.!?]+$", "", text).strip()
    text = re.sub(r"\s+(?:please|now|for me)$", "", text, flags=re.IGNORECASE).strip()
    # "computer control" is the same switch as "mouse control".
    return re.sub(r"\bcomputer\s+control\b", "mouse control", text, flags=re.IGNORECASE)


def _amount(raw: str | None, steps: dict) -> int:
    if not raw:
        return steps["default"]
    raw = " ".join(raw.lower().split())
    if raw.isdigit():
        return int(raw)
    if raw in _WORD_NUMBERS:
        return _WORD_NUMBERS[raw]
    return steps[_FUZZY.get(raw, "default")]


def _read_target(m: re.Match, group: str) -> dict | None:
    """{"position": name} | {"x": .., "y": ..} | {"here": True} | None."""
    d = m.groupdict()
    pos = d.get(group + "pos")
    if pos:
        return {"position": _POSITION_WORDS[" ".join(pos.lower().split())]}
    if d.get(group + "x") is not None:
        return {"x": int(d[group + "x"]), "y": int(d[group + "y"])}
    if d.get(group + "here"):
        return {"here": True}
    return None


def match(text: str) -> dict | None:
    """Parameters for a mouse command, or None if the text is not one."""
    t = _bare(_clean(text))
    if not t:
        return None

    m = TOGGLE_RE.match(t)
    if m:
        word = (m.group("a") or m.group("b") or m.group("c") or m.group("d") or m.group("e")).lower()
        word = " ".join(word.split())
        on = word in ("on", "enable", "activate", "start", "allow", "take control of", "control")
        return {"action": "toggle", "on": on}
    if WHERE_RE.match(t):
        return {"action": "where"}

    m = MOVE_TO_RE.match(t)
    if m:
        target = _read_target(m, "to")
        if target and not target.get("here"):
            return {"action": "move", **target}

    m = MOVE_BY_RE.match(t)
    if m:
        direction = (m.group("dir") or m.group("dir2")).lower()
        n = _amount(m.group("n") or m.group("n2"), _MOVE_STEP)
        dx = {"left": -n, "right": n}.get(direction, 0)
        dy = {"up": -n, "down": n}.get(direction, 0)
        return {"action": "move_by", "dx": dx, "dy": dy}

    m = CLICK_RE.match(t)
    if m:
        kind = (m.group("kind") or m.group("kind2") or "left").lower()
        params = {"action": "click",
                  "button": kind if kind in ("left", "right", "middle") else "left",
                  "clicks": {"double": 2, "triple": 3}.get(kind, 1)}
        target = _read_target(m, "at")
        if not target and m.group("atpos2"):
            target = {"position": _POSITION_WORDS[" ".join(m.group("atpos2").lower().split())]}
        if target and not target.get("here"):
            params.update(target)
        return params

    m = SCROLL_RE.match(t)
    if m:
        return {"action": "scroll", "direction": m.group("dir").lower(),
                "amount": _amount(m.group("n"), _SCROLL_STEP)}

    m = DRAG_RE.match(t)
    if m:
        to = _read_target(m, "to")
        if to and not to.get("here"):
            params = {"action": "drag", "to": to}
            start = _read_target(m, "from")
            if start and not start.get("here"):
                params["from"] = start
            return params

    if HOLD_RE.match(t):
        return {"action": "hold"}
    if RELEASE_RE.match(t):
        return {"action": "release"}
    return None


def _point(target: dict) -> tuple[int, int]:
    if "position" in target:
        return mouse_control.named_point(target["position"])
    return int(target["x"]), int(target["y"])


def handle(params: dict) -> str:
    """Run a parsed mouse command and return what to say back."""
    action = params.get("action")
    if action == "toggle":
        if not params.get("on"):
            mouse_control.set_enabled(False)
            return "Computer control is off."
        if mouse_control.is_enabled():
            return "Computer control is already on."
        # Commands also arrive from Discord, Slack, Telegram and the web dashboard,
        # so only someone at the PC can switch mouse control on.
        return ("For safety, computer control can only be switched on at your PC: click "
                "Computer control in IRA's right panel or press Ctrl+Shift+M.")
    try:
        if action == "where":
            if not mouse_control.is_enabled():
                return mouse_control.OFF_MESSAGE
            x, y = mouse_control.position()
            return f"The mouse is at {x}, {y}."
        if action == "move":
            return mouse_control.move_to(*_point(params))
        if action == "move_by":
            return mouse_control.move_by(params.get("dx", 0), params.get("dy", 0))
        if action == "click":
            if "position" in params or "x" in params:
                moved = mouse_control.move_to(*_point(params))
                if not moved.startswith("Moved"):
                    return moved
            return mouse_control.click(params.get("button", "left"), params.get("clicks", 1))
        if action == "scroll":
            return mouse_control.scroll(params.get("direction", "down"), params.get("amount", 3))
        if action == "drag":
            start = _point(params["from"]) if params.get("from") else None
            return mouse_control.drag_to(*_point(params["to"]), start=start)
        if action == "hold":
            return mouse_control.hold()
        if action == "release":
            return mouse_control.release()
    except mouse_control.MouseControlOff as off:
        return str(off)
    except ImportError:
        return "Mouse control needs PyAutoGUI. Run: pip install pyautogui"
    except Exception as exc:
        return f"I couldn't do that with the mouse: {exc}"
    return "I didn't understand that mouse command."
