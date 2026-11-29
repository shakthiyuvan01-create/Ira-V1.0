"""Estimate calories and macros from a photo of food (camera, a file, or the screen).

IRA's own implementation of a nutrition-from-photo feature. It uses IRA's vision
providers with fallback (core/vision.py), so it works with whichever vision key
is available. Results are estimates from a photo, and IRA says so.
"""
from __future__ import annotations

import base64
from pathlib import Path

_PROMPT = (
    "Identify the food and drink in this photo and estimate the nutrition for the whole "
    "portion shown. Reply in this format and nothing else:\n"
    "Food: <items with rough portion sizes>\n"
    "Calories: <number> kcal\n"
    "Protein: <g> g, Carbs: <g> g, Fat: <g> g, Fibre: <g> g\n"
    "Note: <one short health note>\n"
    "If there is no food in the photo, reply exactly: No food visible."
)


def food_nutrition(parameters: dict | None = None, player=None) -> str:
    from core import vision

    p = parameters or {}
    source = (p.get("source") or "camera").strip().lower()
    path = str(p.get("path") or "").strip().strip('"')
    try:
        if path:
            data = Path(path).read_bytes()
            mime = "image/png" if path.lower().endswith(".png") else "image/jpeg"
        elif source == "screen":
            from actions.screen_processor import _capture_screen
            data, mime = _capture_screen()
        else:
            from actions.screen_processor import _capture_camera
            data, mime = _capture_camera()
    except FileNotFoundError:
        return f"I can't find the image {path}."
    except Exception as exc:
        return f"I couldn't get a picture from the {source}: {exc}"

    question = _PROMPT + (f"\nThe user says: {p['note']}" if p.get("note") else "")
    answer = vision.describe(question, base64.b64encode(data).decode("ascii"), mime)
    if answer.strip().lower().startswith("no food"):
        return "I don't see any food in that picture."
    return answer.strip() + "\n(Estimated from a photo, so treat the numbers as approximate.)"


TOOL = {
    "name": "food_nutrition",
    "description": (
        "Estimate calories, protein, carbs, fat and fibre for a meal from a photo: the webcam "
        "(default), the screen, or an image file. Use when the user asks how many calories are "
        "in their food or meal."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "source": {"type": "STRING", "description": "camera (default) or screen"},
            "path": {"type": "STRING", "description": "Optional image file path"},
            "note": {"type": "STRING", "description": "Optional detail from the user, e.g. 'two rotis and dal'"},
        },
        "required": [],
    },
    "handler": food_nutrition,
}
