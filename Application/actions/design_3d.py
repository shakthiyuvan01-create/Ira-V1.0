"""3D design by voice: the tool behind IRA 3D Studio.

"Ira, open 3D studio", then "add a red sphere", "move it up 2", "rotate the cube 45
degrees", "make it metallic", "duplicate it", "delete the sphere", "undo",
"save the scene as robot", "export as GLB", "import C:\\models\\chair.glb",
"gesture mode on" (move objects with your hands through the webcam).
Scenes are saved in Application/assets/studio_scenes; exports go to
Application/Data/3D Studio (ignored by Git) unless a full path is given.
"""
from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parents[1] / "Data" / "3D Studio"
MODEL_SUFFIXES = (".glb", ".gltf", ".obj", ".fbx")
MAX_IMPORT_BYTES = 200 * 1024 * 1024


def _studio():
    from core.studio_window import StudioWindow
    window = StudioWindow.instance()
    if window is None:
        raise RuntimeError("the 3D studio window could not be created")
    return window


def _target_path(name: str, suffix: str) -> Path:
    name = (name or "").strip().strip('"')
    if re.match(r"^[A-Za-z]:[\\/]", name):
        path = Path(name)
        return path if path.suffix.lower() == suffix else path.with_suffix(suffix)
    stem = re.sub(r"[^A-Za-z0-9 _-]+", "", name).strip() or time.strftime("design_%Y%m%d_%H%M%S")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    return OUT_DIR / f"{stem}{suffix}"


def _import_command(raw: str) -> dict:
    """Read a 3D model (and, for .gltf, the files it points to) for the studio."""
    path = Path(str(raw).strip().strip('"'))
    if not path.is_file():
        raise RuntimeError(f"there is no file at {path}")
    if path.suffix.lower() not in MODEL_SUFFIXES:
        raise RuntimeError("I can import .glb, .gltf, .obj and .fbx files")
    files = [path]
    if path.suffix.lower() == ".gltf":
        doc = json.loads(path.read_text(encoding="utf-8"))
        for item in doc.get("buffers", []) + doc.get("images", []):
            uri = item.get("uri", "")
            if uri and not uri.startswith("data:") and (path.parent / uri).is_file():
                files.append(path.parent / uri)
    if sum(f.stat().st_size for f in files) > MAX_IMPORT_BYTES:
        raise RuntimeError("that model is over 200 MB")
    return {"op": "import", "main": path.name,
            "files": {f.name: base64.b64encode(f.read_bytes()).decode("ascii") for f in files}}


def design_3d(parameters: dict | None = None, player=None) -> str:
    p = dict(parameters or {})
    action = (p.pop("action", "") or "open").strip().lower()
    try:
        studio = _studio()
        if action == "open":
            studio.open()
            return "Opened IRA 3D Studio. Tell me what to add."
        if action == "close":
            studio.close_studio()
            return "Closed the 3D studio."
        studio.open()

        if action == "gesture":
            on = p.get("on", True)
            if isinstance(on, str):
                on = on.strip().lower() not in ("false", "off", "no", "0", "stop", "disable")
            return studio.set_gesture_mode(bool(on))

        if action in ("save", "export"):
            fmt = "json" if action == "save" else str(p.get("format") or "glb").lower()
            if action == "save":
                from core import studio_scenes
                result = studio.run({"op": "save"})
                path = studio_scenes.save_scene(p.get("path") or p.get("name") or "", result.get("data", "{}"))
                return f"Saved the scene to {path}."
            result = studio.run({"op": "export", "format": fmt})
            exported = result.get("export")
            if not exported:
                return "The export did not finish."
            path = _target_path(p.get("path") or p.get("name") or "", "." + exported["format"])
            path.parent.mkdir(parents=True, exist_ok=True)
            if exported["format"] == "glb":
                path.write_bytes(base64.b64decode(exported["data"]))
            else:
                path.write_text(exported["data"], encoding="utf-8")
            return f"Exported the design to {path}."

        if action == "load":
            from core import studio_scenes
            wanted = p.get("path") or p.get("name") or ""
            candidates = [Path(str(wanted).strip('"')), studio_scenes.scene_path(wanted),
                          _target_path(wanted, ".json")]          # older saves lived in Data/3D Studio
            path = next((c for c in candidates if c.is_file()), None)
            if path is None:
                return f"I can't find a saved scene called {wanted or 'that'}."
            return studio.run({"op": "load", "data": path.read_text(encoding="utf-8")})["message"]

        if action == "import":
            return studio.run(_import_command(p.get("path") or p.get("name") or ""))["message"]

        command = {"op": {"move": "transform", "rotate": "transform", "scale": "transform",
                          "color": "material", "remove": "delete"}.get(action, action)}
        command.update({k: v for k, v in p.items() if v not in (None, "")})
        if action == "move" and "direction" in command:
            command["move"] = command.pop("direction")
        if action == "rotate" and "degrees" in command:
            command["rotate"] = command.pop("degrees")
        if action == "scale" and "factor" in command:
            command["scale"] = command.pop("factor")
        return studio.run(command)["message"]
    except Exception as exc:
        return f"The 3D studio couldn't do that: {exc}"


TOOL = {
    "name": "design_3d",
    "description": (
        "IRA 3D Studio, a separate window for designing 3D scenes by voice. Actions: open, close, "
        "add (type: cube, sphere, cylinder, cone, plane, torus, light, or a ready-made object: pencil, "
        "eraser, mug, chair, table, car, rocket, tree; optional color, count, name), "
        "import (path to a .glb, .gltf, .obj or .fbx file: brings any other 3D object into the scene), "
        "transform (target; move: up/down/left/right/forward/back with amount; rotate degrees with axis "
        "x/y/z; scale factor; size), material (target; color; metalness 0-1; roughness 0-1), delete, "
        "duplicate, select, rename (name), group (targets, name), camera (view: front/top/side/back/reset), "
        "undo, redo, clear, list, save (name), load (name or path), export (format glb or obj; name or path), "
        "gesture (on: true/false; webcam hand control: pinch or fist grabs and moves objects, two hands scale "
        "and rotate). "
        "Target is an object name like cube1, a type like 'sphere', a group name, 'it' for the selected "
        "object, or 'all'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "open | add | import | transform | material | delete | duplicate | select | rename | group | camera | undo | redo | clear | list | save | load | export | gesture | close"},
            "on": {"type": "BOOLEAN", "description": "For gesture: true turns hand control on, false off"},
            "type": {"type": "STRING", "description": "Shape for add"},
            "target": {"type": "STRING", "description": "Object to change: name, type, group, 'it' or 'all'"},
            "targets": {"type": "STRING", "description": "Objects for group, comma separated"},
            "name": {"type": "STRING", "description": "New name, group name, or file name for save/export"},
            "color": {"type": "STRING", "description": "Colour name or hex, e.g. red or #ff8800"},
            "count": {"type": "NUMBER", "description": "How many to add"},
            "move": {"type": "STRING", "description": "Direction: up, down, left, right, forward, back"},
            "amount": {"type": "NUMBER", "description": "Distance for move (default 1)"},
            "rotate": {"type": "NUMBER", "description": "Degrees to rotate"},
            "axis": {"type": "STRING", "description": "Rotation axis x, y or z (default y)"},
            "scale": {"type": "NUMBER", "description": "Scale factor, e.g. 2 for twice as big"},
            "size": {"type": "NUMBER", "description": "Absolute size factor"},
            "metalness": {"type": "NUMBER", "description": "0 to 1"},
            "roughness": {"type": "NUMBER", "description": "0 to 1"},
            "view": {"type": "STRING", "description": "Camera view"},
            "format": {"type": "STRING", "description": "glb or obj"},
            "path": {"type": "STRING", "description": "Full file path for save, load, export or import"},
        },
        "required": ["action"],
    },
    "handler": design_3d,
}
