"""Instant voice commands for IRA 3D Studio.

Simple design commands ("add a red cube", "move it up 2", "delete the sphere")
are parsed here and sent straight to the studio, so they work in well under a
second without waiting for a language model. Anything unusual falls through to
the model, which has the full design_3d tool.
"""
from __future__ import annotations

import re

SHAPES = (r"(cube|box|sphere|ball|cylinder|tube|pillar|cone|pyramid|plane|floor|ground|torus|donut|ring|light|lamp"
          r"|pencil|eraser|rubber|mug|cup|chair|table|desk|car|rocket|tree)s?")
COLORS = (
    "red|green|blue|yellow|orange|purple|violet|pink|white|black|gray|grey|silver|gold|brown|cyan|"
    "magenta|teal|navy|maroon|olive|lime|indigo|turquoise|beige|coral|crimson|salmon|skyblue|lightblue|"
    "darkblue|darkgreen|lightgreen|hotpink"
)
_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
            "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_TARGET = r"(?:the\s+)?(.+?)"

OPEN_RE = re.compile(
    r"^(?:open|start|launch|show)\s+(?:the\s+|my\s+)?(?:3d|3-d|three\s*d)\s+(?:studio|designer|design(?:er)?|editor)$"
    r"|^design\s+with\s+ira$|^(?:let'?s\s+)?design\s+(?:something\s+)?in\s+3d$|^3d\s+studio$",
    re.IGNORECASE,
)


_HANDS = r"(?:gesture|gestures|hand|hands)(?:\s+(?:mode|control|controls|tracking|gestures?))?"
GESTURE_RES = (
    (re.compile(rf"^(?:turn|switch)\s+(on|off)\s+(?:the\s+|my\s+)?{_HANDS}$"), None),
    (re.compile(rf"^(?:turn|switch)\s+(?:the\s+|my\s+)?{_HANDS}\s+(on|off)$"), None),
    (re.compile(rf"^(?:the\s+)?{_HANDS}\s+(on|off)$"), None),
    (re.compile(rf"^(start|enable|activate|use|stop|disable|deactivate|end|exit|close)\s+(?:the\s+|my\s+)?{_HANDS}$"), None),
    (re.compile(r"^(?:control|move|use)\s+(?:it|this|the\s+(?:3d\s+)?studio|the\s+objects?|the\s+scene|3d\s+studio)"
                r"\s+(?:with|using)\s+(?:my\s+)?(?:hands?|gestures?|hand\s+gestures?)$"), True),
)
_OFF_WORDS = {"off", "stop", "disable", "deactivate", "end", "exit", "close"}


def gesture_command(text: str) -> dict | None:
    """{"action": "gesture", "on": bool} for "gesture mode on/off" and friends."""
    t = _clean(text)
    for pattern, fixed in GESTURE_RES:
        m = pattern.match(t)
        if m:
            on = fixed if fixed is not None else m.group(1) not in _OFF_WORDS
            return {"action": "gesture", "on": on}
    return None


def is_open_command(text: str) -> bool:
    return bool(OPEN_RE.match(_clean(text)))


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip().rstrip(".!?").lower()
    text = re.sub(r"^(?:hey\s+)?ira\s*[,:]?\s+", "", text)
    text = re.sub(r"\s+(?:please|now|for me)$", "", text)
    return re.sub(r"^(?:please|can you|could you)\s+", "", text).strip()


def _color(word: str) -> str | None:
    word = word.replace(" ", "")
    if re.fullmatch(r"#?[0-9a-f]{6}", word):
        return word if word.startswith("#") else "#" + word
    return word if re.fullmatch(COLORS, word) else None


def match(text: str) -> dict | None:
    """design_3d parameters for a simple studio command, or None."""
    t = _clean(text)
    if not t:
        return None
    if OPEN_RE.match(t):
        return {"action": "open"}
    if re.match(r"^(?:close|exit|hide)\s+(?:the\s+)?(?:3d\s+)?(?:studio|designer)$", t):
        return {"action": "close"}
    gesture = gesture_command(t)
    if gesture:
        return gesture

    m = re.match(rf"^(?:add|create|make|put|insert|place)\s+(\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten)?\s*"
                 rf"(?:({COLORS})\s+)?{SHAPES}(?:\s+(?:called|named)\s+(\w+))?$", t)
    if m:
        count = int(m.group(1)) if (m.group(1) or "").isdigit() else _NUMBERS.get(m.group(1) or "a", 1)
        params = {"action": "add", "type": m.group(3), "count": count}
        if m.group(2):
            params["color"] = m.group(2)
        if m.group(4):
            params["name"] = m.group(4)
        return params

    m = re.match(rf"^(?:make|color|colour|paint|turn)\s+{_TARGET}\s+(?:the\s+colou?r\s+)?([a-z]+|#?[0-9a-f]{{6}})$", t)
    if m and _color(m.group(2)):
        return {"action": "material", "target": m.group(1), "color": _color(m.group(2))}

    m = re.match(rf"^make\s+{_TARGET}\s+(metallic|metal|shiny|glossy|matte|rough)$", t)
    if m:
        finish = {"metallic": (0.9, 0.25), "metal": (0.9, 0.25), "shiny": (0.3, 0.1), "glossy": (0.2, 0.1),
                  "matte": (0.0, 0.9), "rough": (0.0, 1.0)}[m.group(2)]
        return {"action": "material", "target": m.group(1), "metalness": finish[0], "roughness": finish[1]}

    m = re.match(rf"^make\s+{_TARGET}\s+(bigger|larger|smaller|twice as big|half the size|huge|tiny)$", t)
    if m:
        factor = {"bigger": 1.5, "larger": 1.5, "smaller": 0.67, "twice as big": 2, "half the size": 0.5,
                  "huge": 3, "tiny": 0.3}[m.group(2)]
        return {"action": "transform", "target": m.group(1), "scale": factor}

    m = re.match(rf"^(?:move|shift|push)\s+{_TARGET}\s+(up|down|left|right|forward|forwards|back|backward|backwards|closer|away)"
                 r"(?:\s+(?:by\s+)?(\d+(?:\.\d+)?)(?:\s+units?)?)?$", t)
    if m:
        return {"action": "transform", "target": m.group(1), "move": m.group(2).rstrip("s").replace("backward", "back"),
                "amount": float(m.group(3) or 1)}

    m = re.match(rf"^(?:rotate|turn|spin)\s+{_TARGET}\s+(?:by\s+)?(-?\d+(?:\.\d+)?)\s*(?:degrees?)?"
                 r"(?:\s+(?:on|around|about)\s+(?:the\s+)?([xyz])(?:\s*-?\s*axis)?)?$", t)
    if m:
        return {"action": "transform", "target": m.group(1), "rotate": float(m.group(2)), "axis": m.group(3) or "y"}

    m = re.match(rf"^(?:delete|remove|erase|get rid of)\s+{_TARGET}$", t)
    if m and m.group(1) not in ("everything", "all"):
        return {"action": "delete", "target": m.group(1)}
    if re.match(r"^(?:clear|reset|empty)\s+(?:the\s+)?(?:scene|canvas|studio)$|^(?:delete|remove)\s+(?:everything|all)$", t):
        return {"action": "clear"}

    m = re.match(rf"^(?:duplicate|copy|clone)\s+{_TARGET}$", t)
    if m:
        return {"action": "duplicate", "target": m.group(1)}
    m = re.match(rf"^select\s+{_TARGET}$", t)
    if m:
        return {"action": "select", "target": m.group(1)}

    if t in ("undo", "undo that", "go back"):
        return {"action": "undo"}
    if t in ("redo", "redo that"):
        return {"action": "redo"}
    if re.match(r"^(?:what'?s|what is|list)\s+(?:in\s+)?(?:the\s+)?(?:scene|objects)", t):
        return {"action": "list"}

    m = re.match(r"^(?:show\s+(?:the\s+)?|switch to\s+(?:the\s+)?|go to\s+(?:the\s+)?)?(top|front|side|back)\s+view$", t)
    if m:
        return {"action": "camera", "view": m.group(1)}
    if re.match(r"^reset\s+(?:the\s+)?(?:camera|view)$", t):
        return {"action": "camera", "view": "reset"}

    m = re.match(r"^export(?:\s+(?:it|the scene|the design|this))?(?:\s+as\s+(?:an?\s+)?(glb|obj))?"
                 r"(?:\s+(?:file\s+)?(?:called|named|as)\s+(.+))?$", t)
    if m:
        return {"action": "export", "format": m.group(1) or "glb", "name": m.group(2) or ""}
    m = re.match(r"^(?:import|load|open|add)\s+(?:the\s+)?(?:3d\s+)?(?:model|file|object)?\s*"
                 r"([a-z]:[\\/].+\.(?:glb|gltf|obj|fbx))$", t)
    if m:
        # paths were lower-cased by _clean; Windows paths are case-insensitive
        return {"action": "import", "path": m.group(1)}
    m = re.match(r"^save(?:\s+(?:the\s+)?(?:scene|design))?(?:\s+as\s+(.+))?$", t)
    if m:
        return {"action": "save", "name": m.group(1) or ""}
    return None
