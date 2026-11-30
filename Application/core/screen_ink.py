"""
core/screen_ink.py — what IRA draws on the screen, before anything is drawn.

IRA can point at things and sketch over the user's screen: a ring around the
button to press, an arrow from one place to another, an underline under a
line of text, a short label, or a card with a list. The model describes marks
on a 0–1000 grid laid over the screenshot (the grid Gemini already uses for
boxes), so the marks land in the right place whatever the screen's size or
Windows' display scaling.

This module is pure: it builds the prompt, reads the model's JSON, checks and
clamps every mark, and turns grid positions into pixels for a given screen
rectangle. core/ink_window.py paints the result; actions/screen_ink.py is the
voice tool. Everything here is covered by core/tests/test_screen_ink.py.

Idea credit: pointing and drawing on the real screen, the 0–1000 grid and
parts that follow-ups can refer to follow Jarvis by Eric Tech
(github.com/EricTechPro/jarvis), based on Roamies by Ken Kai. Independent
Python implementation; no code was copied.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

GRID = 1000
MAX_MARKS = 8
MAX_LABEL = 60
MAX_CARD_ITEMS = 10
KINDS = ("circle", "box", "arrow", "underline", "dot", "label")
COLORS = {
    "cyan": (0, 212, 255), "yellow": (255, 214, 10), "green": (52, 211, 153),
    "red": (255, 92, 92), "pink": (255, 105, 180), "white": (240, 244, 248),
}
DEFAULT_COLOR = "cyan"


@dataclass
class Mark:
    kind: str
    # Grid coordinates, 0..1000. Boxes use (x1, y1, x2, y2); points use x1, y1;
    # arrows go from (x1, y1) to (x2, y2).
    x1: float
    y1: float
    x2: float = 0.0
    y2: float = 0.0
    label: str = ""
    color: str = DEFAULT_COLOR

    def to_pixels(self, left: int, top: int, width: int, height: int) -> dict:
        sx, sy = width / GRID, height / GRID
        return {
            "kind": self.kind,
            "x1": left + self.x1 * sx, "y1": top + self.y1 * sy,
            "x2": left + self.x2 * sx, "y2": top + self.y2 * sy,
            "label": self.label, "rgb": COLORS.get(self.color, COLORS[DEFAULT_COLOR]),
        }


@dataclass
class Plan:
    say: str = ""
    marks: list[Mark] = field(default_factory=list)
    card_title: str = ""
    card_items: list[str] = field(default_factory=list)


def _clamp(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f:  # NaN
        return None
    return max(0.0, min(float(GRID), f))


def _clean_text(text: Any, limit: int = MAX_LABEL) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s[:limit].rstrip() + ("…" if len(s) > limit else "")


def _box(raw: Any) -> Optional[tuple[float, float, float, float]]:
    """Gemini's native box order is [ymin, xmin, ymax, xmax]."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    vals = [_clamp(v) for v in raw]
    if any(v is None for v in vals):
        return None
    ymin, xmin, ymax, xmax = vals
    if xmax < xmin:
        xmin, xmax = xmax, xmin
    if ymax < ymin:
        ymin, ymax = ymax, ymin
    if xmax - xmin < 2 or ymax - ymin < 2:
        return None
    return xmin, ymin, xmax, ymax


def _point(raw: Any) -> Optional[tuple[float, float]]:
    """Points are [y, x], matching the box order."""
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        return None
    y, x = (_clamp(v) for v in raw)
    if x is None or y is None:
        return None
    return x, y


def parse_mark(raw: Any) -> Optional[Mark]:
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or raw.get("type") or "").strip().lower()
    kind = {"ring": "circle", "rect": "box", "rectangle": "box", "highlight": "box",
            "line": "arrow", "point": "dot", "text": "label", "note": "label"}.get(kind, kind)
    if kind not in KINDS:
        return None
    label = _clean_text(raw.get("label") or raw.get("text"))
    color = str(raw.get("color") or DEFAULT_COLOR).lower()
    if color not in COLORS:
        color = DEFAULT_COLOR

    if kind in ("circle", "box", "underline"):
        b = _box(raw.get("box") or raw.get("box_2d"))
        if not b:
            return None
        return Mark(kind, b[0], b[1], b[2], b[3], label, color)
    if kind == "arrow":
        a, b = _point(raw.get("from")), _point(raw.get("to"))
        if not a or not b or (abs(a[0] - b[0]) < 5 and abs(a[1] - b[1]) < 5):
            return None
        return Mark(kind, a[0], a[1], b[0], b[1], label, color)
    p = _point(raw.get("at") or raw.get("point"))
    if not p:
        b = _box(raw.get("box") or raw.get("box_2d"))
        if b:
            p = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    if not p or (kind == "label" and not label):
        return None
    return Mark(kind, p[0], p[1], p[0], p[1], label, color)


def _json_object(text: str) -> Optional[dict]:
    text = str(text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else ({"marks": data} if isinstance(data, list) else None)
    except ValueError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(text[start:end + 1])
            return data if isinstance(data, dict) else None
        except ValueError:
            return None
    return None


def parse_plan(text: str) -> Plan:
    """The model's answer → a checked Plan. Bad marks are dropped, never guessed."""
    data = _json_object(text)
    if data is None:
        return Plan(say=_clean_text(text, 400))
    marks = []
    for raw in data.get("marks") or []:
        m = parse_mark(raw)
        if m:
            marks.append(m)
        if len(marks) >= MAX_MARKS:
            break
    card = data.get("card") if isinstance(data.get("card"), dict) else {}
    items = [_clean_text(i, 90) for i in (card.get("items") or []) if _clean_text(i, 90)]
    return Plan(
        say=_clean_text(data.get("say") or data.get("answer"), 400),
        marks=marks,
        card_title=_clean_text(card.get("title"), 50),
        card_items=items[:MAX_CARD_ITEMS],
    )


def marks_from_args(raw_marks: Iterable[Any]) -> list[Mark]:
    out = []
    for raw in raw_marks or []:
        m = parse_mark(raw)
        if m:
            out.append(m)
        if len(out) >= MAX_MARKS:
            break
    return out


def show_me_prompt(question: str) -> str:
    return (
        "You are IRA, a desktop assistant looking at the user's screen. The user asked: "
        f"\"{_clean_text(question, 300)}\".\n"
        "Answer by drawing on their screen. Coordinates are on a 0-1000 grid over this image: "
        "boxes are [ymin, xmin, ymax, xmax], points are [y, x].\n"
        "Reply with ONLY this JSON:\n"
        "{\"say\": \"one or two short spoken sentences\",\n"
        " \"marks\": [\n"
        "   {\"kind\": \"circle\", \"box\": [ymin,xmin,ymax,xmax], \"label\": \"1. Click here\"},\n"
        "   {\"kind\": \"arrow\", \"from\": [y,x], \"to\": [y,x], \"label\": \"then drag\"},\n"
        "   {\"kind\": \"underline\", \"box\": [...], \"label\": \"\"},\n"
        "   {\"kind\": \"box\", \"box\": [...], \"label\": \"\"},\n"
        "   {\"kind\": \"label\", \"at\": [y,x], \"label\": \"short note\"}\n"
        " ],\n"
        " \"card\": {\"title\": \"optional\", \"items\": [\"optional step list\"]}}\n"
        f"Use at most {MAX_MARKS} marks, number steps in labels, keep labels under 6 words. "
        "Only mark things you can actually see. If the thing isn't on screen, return no marks and "
        "say where to find it."
    )


def point_prompt(target: str) -> str:
    return (
        f"Find \"{_clean_text(target, 200)}\" in this screenshot. Reply with ONLY JSON: "
        "{\"say\": \"short sentence\", \"marks\": [{\"kind\": \"circle\", \"box\": [ymin,xmin,ymax,xmax], "
        "\"label\": \"short name\"}]} on a 0-1000 grid. If it isn't visible, reply with "
        "{\"say\": \"where it probably is\", \"marks\": []}."
    )


def area_prompt(question: str) -> str:
    q = _clean_text(question, 300) or "What is this? Explain it briefly."
    return (f"The user selected this part of their screen and asked: \"{q}\". "
            "Answer in two or three short spoken sentences. No markdown.")


def area_fraction(sel: tuple[float, float, float, float], screen: tuple[float, float, float, float]
                  ) -> Optional[tuple[float, float, float, float]]:
    """A selection rectangle (x, y, w, h) inside a screen (left, top, w, h) as
    fractions 0..1, ready to crop a screenshot of any resolution."""
    sx, sy, sw, sh = sel
    left, top, width, height = screen
    if width <= 0 or height <= 0 or sw < 8 or sh < 8:
        return None
    fx1 = max(0.0, min(1.0, (sx - left) / width))
    fy1 = max(0.0, min(1.0, (sy - top) / height))
    fx2 = max(0.0, min(1.0, (sx + sw - left) / width))
    fy2 = max(0.0, min(1.0, (sy + sh - top) / height))
    if fx2 - fx1 <= 0.005 or fy2 - fy1 <= 0.005:
        return None
    return fx1, fy1, fx2, fy2
