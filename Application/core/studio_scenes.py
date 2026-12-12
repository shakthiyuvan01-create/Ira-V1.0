"""Saved 3D Studio scenes: JSON files in Application/assets/studio_scenes/.

A scene file lists every object (type, position, rotation, scale, colour) and
carries the files of any imported 3D models, so it opens the same on any PC.
Used by the Save/Open buttons in the studio and by the design_3d voice tool.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

SCENES_DIR = Path(__file__).resolve().parents[1] / "assets" / "studio_scenes"


def safe_name(name: str) -> str:
    stem = re.sub(r"\.json$", "", str(name or "").strip(), flags=re.IGNORECASE)
    stem = re.sub(r"[^A-Za-z0-9 _-]+", "", stem).strip()
    return stem[:80] or time.strftime("scene_%Y%m%d_%H%M%S")


def scene_path(name: str) -> Path:
    raw = str(name or "").strip().strip('"')
    if re.match(r"^[A-Za-z]:[\\/]", raw) or raw.startswith("/"):
        path = Path(raw)
        return path if path.suffix.lower() == ".json" else path.with_suffix(".json")
    return SCENES_DIR / f"{safe_name(raw)}.json"


def save_scene(name: str, data: str) -> Path:
    json.loads(data)                      # refuse to write something that isn't a scene
    path = scene_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(data, encoding="utf-8")
    tmp.replace(path)
    return path


def list_scenes() -> list[str]:
    if not SCENES_DIR.is_dir():
        return []
    files = sorted(SCENES_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [p.stem for p in files]


def load_scene(name: str) -> str | None:
    path = scene_path(name)
    return path.read_text(encoding="utf-8") if path.is_file() else None
