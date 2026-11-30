"""
actions/screen_ink.py — "show me", "point at it", "what's this?": IRA draws on your screen.

One tool, `screen_ink`, with these actions:

  show_me   question → screenshot → the vision model plans marks → IRA rings,
            arrows and labels the answer on the real screen and says it.
            ("show me how to turn on dark mode here")
  point     find one thing and ring it. ("where's the export button?")
  draw      draw marks the model already worked out (0–1000 grid), for
            follow-ups like "circle the second one too".
  card      a floating list card ("show the steps as a list").
  ask_area  a crosshair appears; the user drags a box around anything and
            IRA answers about just that part. ("what's this?")
  clear     remove everything.

Nothing here clicks or types: ink is only drawn, and the overlay lets the mouse
through, so it is always safe to show.

Idea credit: follows Jarvis by Eric Tech (github.com/EricTechPro/jarvis), based
on Roamies by Ken Kai. Independent Python implementation; no code was copied.
"""

from __future__ import annotations

import base64
import io
import time
from typing import Optional

from core import screen_ink as ink

_last_plan: Optional[ink.Plan] = None


def _grab_primary() -> tuple[Optional[bytes], tuple[int, int]]:
    """JPEG of the primary monitor and its pixel size."""
    try:
        import mss
        from PIL import Image
        with mss.mss() as sct:
            shot = sct.grab(sct.monitors[1])
            img = Image.frombytes("RGB", shot.size, shot.rgb)
    except Exception as e:
        print(f"[Ink] screen capture failed: {e}")
        return None, (0, 0)
    size = img.size
    img.thumbnail((1600, 1600))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return buf.getvalue(), size


def _crop(jpeg: bytes, frac: tuple[float, float, float, float]) -> bytes:
    from PIL import Image
    img = Image.open(io.BytesIO(jpeg))
    w, h = img.size
    x1, y1, x2, y2 = frac
    part = img.crop((int(x1 * w), int(y1 * h), max(int(x2 * w), int(x1 * w) + 1),
                     max(int(y2 * h), int(y1 * h) + 1)))
    buf = io.BytesIO()
    part.convert("RGB").save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def _ask_vision(prompt: str, jpeg: bytes, *, json_mode: bool) -> str:
    from core.vision import describe
    return describe(prompt, base64.b64encode(jpeg).decode("ascii"), "image/jpeg",
                    skip=("ollama",), fast=json_mode)


def _render(plan: ink.Plan, hold: float = 14.0) -> bool:
    from core import ink_window
    left, top, width, height = ink_window.primary_rect()
    marks = [m.to_pixels(left, top, width, height) for m in plan.marks]
    if not marks and not plan.card_items and not plan.card_title:
        return False
    return ink_window.show_marks(marks, plan.card_title, plan.card_items, hold)


def _summary(plan: ink.Plan, drew: bool) -> str:
    say = plan.say or ("I've marked it on your screen." if drew else "")
    if drew:
        return f"{say} (Shown on screen with {len(plan.marks)} mark(s). Say it out loud briefly; don't read the labels.)"
    return say or "I couldn't spot that on the screen."


def _show_me(question: str, point_only: bool = False) -> str:
    global _last_plan
    if not question.strip():
        return "What should I show you?"
    from core import ink_window
    ink_window.clear()
    time.sleep(0.12)  # let the old ink leave the screen before the screenshot
    jpeg, _ = _grab_primary()
    if not jpeg:
        return "I couldn't take a screenshot to look at."
    prompt = ink.point_prompt(question) if point_only else ink.show_me_prompt(question)
    try:
        answer = _ask_vision(prompt, jpeg, json_mode=True)
    except Exception as e:
        return f"I couldn't look at the screen right now: {str(e)[:160]}"
    plan = ink.parse_plan(answer)
    if point_only:
        plan.card_title, plan.card_items = "", []
        plan.marks = plan.marks[:2]
    _last_plan = plan
    return _summary(plan, _render(plan))


def _ask_area(question: str) -> str:
    from core import ink_window
    sel = ink_window.select_area(timeout=60.0)
    if not sel:
        return "No area was selected, so I left it."
    x, y, w, h, screen = sel
    frac = ink.area_fraction((x, y, w, h), screen)
    if not frac:
        return "That area was too small to read."
    time.sleep(0.15)  # the dimmed selector must be gone before the screenshot
    jpeg, _ = _grab_primary()
    if not jpeg:
        return "I couldn't take a screenshot to look at."
    try:
        answer = _ask_vision(ink.area_prompt(question), _crop(jpeg, frac), json_mode=False)
    except Exception as e:
        return f"I couldn't look at that area right now: {str(e)[:160]}"
    # Keep a ring around what was asked about while IRA answers.
    g = ink.GRID
    ring = ink.Mark("box", frac[0] * g, frac[1] * g, frac[2] * g, frac[3] * g, "", "cyan")
    _render(ink.Plan(marks=[ring]), hold=8.0)
    return answer.strip()


def screen_ink(parameters: dict | None = None, player=None, **_) -> str:
    params = parameters or {}
    action = str(params.get("action") or "show_me").strip().lower()
    question = str(params.get("question") or params.get("text") or params.get("target") or "")
    try:
        from core import ink_window
        if not ink_window.available():
            return "The screen overlay isn't available right now."
    except ImportError as e:
        return f"The screen overlay isn't available: {e}"

    if player is not None:
        try:
            player.write_log(f"[ink] {action} {question[:60]}")
        except Exception:
            pass

    if action == "clear":
        ink_window.clear()
        return "Cleared the screen."
    if action == "show_me":
        return _show_me(question)
    if action == "point":
        return _show_me(question, point_only=True)
    if action == "ask_area":
        return _ask_area(question)
    if action == "draw":
        plan = ink.Plan(marks=ink.marks_from_args(params.get("marks") or []))
        if _last_plan and params.get("keep"):
            plan.marks = (_last_plan.marks + plan.marks)[: ink.MAX_MARKS]
        if not plan.marks:
            return "Those marks weren't valid, so nothing was drawn."
        return _summary(plan, _render(plan))
    if action == "card":
        items = [str(i) for i in (params.get("items") or []) if str(i).strip()]
        plan = ink.Plan(card_title=ink._clean_text(params.get("title"), 50),
                        card_items=[ink._clean_text(i, 90) for i in items][: ink.MAX_CARD_ITEMS])
        if not plan.card_items:
            return "There was nothing to list."
        _render(plan, hold=float(params.get("seconds") or 20))
        return f"Showing a list of {len(plan.card_items)} item(s) on screen."
    return "Unknown screen_ink action. Use show_me, point, draw, card, ask_area or clear."


TOOL = {
    "name": "screen_ink",
    "description": (
        "Draw on the user's screen to SHOW instead of just tell. Use action=show_me when the user "
        "asks how to do something in the app in front of them ('show me how…', 'where do I…', "
        "'which one should I click'): IRA looks at the screen and rings, arrows and labels the "
        "answer. action=point to ring one thing ('where's the save button'). action=ask_area when "
        "the user says 'what's this' or wants to ask about part of the screen: they drag a box. "
        "action=card shows a list (title + items) as a floating card. action=draw draws marks you "
        "give on a 0-1000 grid (boxes [ymin,xmin,ymax,xmax], points [y,x]; kinds circle, box, "
        "underline, arrow(from,to), dot, label). action=clear removes them. Ink never clicks."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "show_me | point | ask_area | card | draw | clear"},
            "question": {"type": "STRING", "description": "What the user wants shown, found or explained"},
            "title": {"type": "STRING", "description": "card: title"},
            "items": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "card: list items"},
            "marks": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                "kind": {"type": "STRING"}, "label": {"type": "STRING"}, "color": {"type": "STRING"},
                "box": {"type": "ARRAY", "items": {"type": "NUMBER"}},
                "from": {"type": "ARRAY", "items": {"type": "NUMBER"}},
                "to": {"type": "ARRAY", "items": {"type": "NUMBER"}},
                "at": {"type": "ARRAY", "items": {"type": "NUMBER"}},
            }}, "description": "draw: marks on the 0-1000 grid"},
            "keep": {"type": "BOOLEAN", "description": "draw: keep the previous marks too"},
            "seconds": {"type": "NUMBER", "description": "card: how long to show it"},
        },
        "required": ["action"],
    },
    "handler": screen_ink,
}
