"""
core/user_profile.py — Yuvan's profile, read by IRA at runtime.

The profile lives in core/persona/user_profile.json (edit that file to change
it). Everything that needs to know who IRA is talking to goes through here:
the system prompt, spoken status lines, greetings and the HUD.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

PROFILE_PATH = Path(__file__).resolve().parent / "persona" / "user_profile.json"

DEFAULT_PROFILE: Dict[str, Any] = {
    "name": "Yuvan",
    "address_as": "Yuvan",
    "location": {"city": "Kothagudem", "state": "Telangana", "country": "India"},
    "profession": "Software developer (AI developer)",
    "hobbies": ["Developing AIs", "Improving IRA"],
    "language": "English",
}


@lru_cache(maxsize=1)
def _load_cached(mtime: float) -> Dict[str, Any]:
    profile = dict(DEFAULT_PROFILE)
    try:
        data = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            profile.update({k: v for k, v in data.items() if v not in (None, "", [])})
    except Exception:
        pass
    return profile


def load_profile() -> Dict[str, Any]:
    """Return the profile; re-reads the file only when it changes on disk."""
    try:
        mtime = PROFILE_PATH.stat().st_mtime
    except OSError:
        mtime = 0.0
    return _load_cached(mtime)


def address_name() -> str:
    """The name IRA uses when speaking to the user ("Yuvan")."""
    p = load_profile()
    return str(p.get("address_as") or p.get("name") or "Yuvan").strip() or "Yuvan"


def location_text() -> str:
    loc = load_profile().get("location") or {}
    if isinstance(loc, str):
        return loc
    return ", ".join(str(loc[k]) for k in ("city", "state", "country") if loc.get(k))


def prompt_block() -> str:
    """System-prompt block describing the user."""
    p = load_profile()
    name = address_name()
    hobbies = p.get("hobbies") or []
    if isinstance(hobbies, str):
        hobbies = [hobbies]
    lines = [
        "=== USER PROFILE ===",
        f"You are talking to {p.get('name', name)}. Always address him as \"{name}\" "
        f"(never \"sir\", \"user\" or any other title).",
        f"- Name: {p.get('name', name)}",
    ]
    loc = location_text()
    if loc:
        lines.append(f"- Lives in: {loc}")
    if p.get("profession"):
        lines.append(f"- Profession: {p['profession']}")
    if hobbies:
        lines.append(f"- Hobbies: {', '.join(map(str, hobbies))}")
    lines.append(
        f"Use this naturally: {name} builds AI systems and is IRA's own developer, so "
        "technical depth is welcome, and local context (weather, news, time) should "
        f"default to {loc or 'his location'}."
    )
    return "\n".join(lines)
