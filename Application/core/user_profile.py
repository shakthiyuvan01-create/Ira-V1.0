"""
core/user_profile.py — who IRA is talking to, read by IRA at runtime.

The profile lives in core/persona/user_profile.json. On a fresh install that
file does not exist yet: IRA's first-run onboarding (core/onboarding_ui.py)
asks the new user for their name, location, hobbies, news interests and the
personality they want, then writes it here. The owner's own file is never
shipped in the repo (see user_profile.example.json).

Everything that needs to know who IRA is talking to goes through here:
the system prompt, spoken status lines, greetings and the HUD.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

PERSONA_DIR = Path(__file__).resolve().parent / "persona"
PROFILE_PATH = PERSONA_DIR / "user_profile.json"
BACKUP_PATH = PERSONA_DIR / "user_profile.backup.json"

# The built-in persona files and action replies were written for IRA's
# original owner. personalize() swaps this name for the current user's name.
ORIGINAL_OWNER = "Yuvan"

PERSONALITIES: Dict[str, Dict[str, str]] = {
    "smart": {
        "title": "Smart & concise",
        "prompt": (
            "PERSONALITY: smart and concise. Give short, factual answers. Skip small "
            "talk and filler. Use {name}'s name only when greeting or when it helps."
        ),
    },
    "conversational": {
        "title": "Conversational",
        "prompt": (
            "PERSONALITY: warm and conversational. Speak like a friendly companion, "
            "chat naturally, show interest in {name}'s day and hobbies, and use "
            "{name}'s name often."
        ),
    },
}
DEFAULT_PERSONALITY = "smart"

# Used only when no profile file exists (fresh install, before onboarding).
DEFAULT_PROFILE: Dict[str, Any] = {
    "name": "Friend",
    "address_as": "",
    "location": {},
    "profession": "",
    "hobbies": [],
    "news_interests": [],
    "personality": DEFAULT_PERSONALITY,
    "language": "English",
}


@lru_cache(maxsize=4)
def _load_cached(mtime: float) -> Dict[str, Any]:
    profile = dict(DEFAULT_PROFILE)
    try:
        data = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            profile.update({k: v for k, v in data.items() if v not in (None, "", [])})
    except Exception:
        pass
    return profile


def _mtime() -> float:
    try:
        return PROFILE_PATH.stat().st_mtime
    except OSError:
        return 0.0


def load_profile() -> Dict[str, Any]:
    """Return the profile; re-reads the file only when it changes on disk."""
    return dict(_load_cached(_mtime()))


def profile_exists() -> bool:
    """True once a user profile has been saved (onboarding finished)."""
    return PROFILE_PATH.exists()


def save_profile(profile: Dict[str, Any]) -> None:
    """Atomically write the profile and drop the read cache."""
    PERSONA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = PROFILE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, PROFILE_PATH)
    _load_cached.cache_clear()


def reset_profile() -> Path | None:
    """Move the profile aside so onboarding runs again. Returns the backup path."""
    _load_cached.cache_clear()
    if not PROFILE_PATH.exists():
        return None
    os.replace(PROFILE_PATH, BACKUP_PATH)
    return BACKUP_PATH


def previous_profile() -> Dict[str, Any]:
    """Current profile, else the backup from a reset (used to prefill onboarding)."""
    for path in (PROFILE_PATH, BACKUP_PATH):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return {}


def _as_list(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [v.strip() for v in re.split(r"[,\n;]", value) if v.strip()]
    return [str(v).strip() for v in value if str(v).strip()]


def address_name() -> str:
    """The name IRA uses when speaking to the user."""
    p = load_profile()
    return str(p.get("address_as") or p.get("name") or "Friend").strip() or "Friend"


def location_text() -> str:
    loc = load_profile().get("location") or {}
    if isinstance(loc, str):
        return loc
    return ", ".join(str(loc[k]) for k in ("city", "state", "country") if loc.get(k))


def city() -> str:
    loc = load_profile().get("location") or {}
    if isinstance(loc, str):
        return loc.split(",")[0].strip()
    return str(loc.get("city") or "").strip()


def hobbies() -> list[str]:
    return _as_list(load_profile().get("hobbies"))


def news_interests() -> list[str]:
    return _as_list(load_profile().get("news_interests"))


def personality() -> str:
    key = str(load_profile().get("personality") or DEFAULT_PERSONALITY).lower()
    return key if key in PERSONALITIES else DEFAULT_PERSONALITY


_OWNER_RE = re.compile(rf"\b{ORIGINAL_OWNER}\b")


def personalize(text: Any) -> Any:
    """Replace the original owner's name with the current user's name.

    A no-op for the owner. For anyone else, persona files, tool descriptions
    and canned replies that say "Yuvan" now say their name instead.
    """
    if not isinstance(text, str) or ORIGINAL_OWNER not in text:
        return text
    name = address_name()
    if name == ORIGINAL_OWNER:
        return text
    return _OWNER_RE.sub(name, text)


def personalize_in_place(obj: Any) -> Any:
    """Recursively personalize every string inside dicts/lists (tool schemas)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            obj[k] = personalize(v) if isinstance(v, str) else personalize_in_place(v)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            obj[i] = personalize(v) if isinstance(v, str) else personalize_in_place(v)
    return obj


def greeting() -> str:
    """First words IRA says after onboarding, in the chosen personality."""
    name = address_name()
    if personality() == "conversational":
        extra = ""
        h = hobbies()
        if h:
            extra = f" I hear you're into {h[0].lower()}. I'd love to hear about it sometime."
        return (f"Hi {name}! I'm IRA, and I'm so glad to meet you.{extra} "
                "Just talk to me whenever you need anything.")
    return f"Hello {name}. IRA is online and ready."


def prompt_block() -> str:
    """System-prompt block describing the user and the chosen personality."""
    p = load_profile()
    name = address_name()
    full_name = str(p.get("name") or name)
    lines = [
        "=== USER PROFILE ===",
        f"You are talking to {full_name}. Always address them as \"{name}\" "
        f"(never \"sir\", \"user\" or any other title).",
        f"- Name: {full_name}",
    ]
    loc = location_text()
    if loc:
        lines.append(f"- Lives in: {loc}")
    if p.get("profession"):
        lines.append(f"- Profession: {p['profession']}")
    hob = hobbies()
    if hob:
        lines.append(f"- Hobbies: {', '.join(hob)}")
    news = news_interests()
    if news:
        lines.append(f"- News interests: {', '.join(news)}")
    if p.get("language"):
        lines.append(f"- Preferred language: {p['language']}")

    lines.append("How to use this:")
    lines.append(f"- Local context (weather, news, time, places) defaults to {loc or 'their location'}.")
    if hob:
        lines.append("- In small talk, bring up their hobbies naturally; don't force it.")
    if news:
        lines.append(
            "- For news briefings or 'what's new', focus on these topics first: "
            + ", ".join(news) + "."
        )
    if name == ORIGINAL_OWNER:
        lines.append(f"- {name} builds AI systems and is IRA's own developer, so technical depth is welcome.")
    lines.append(PERSONALITIES[personality()]["prompt"].format(name=name))
    return "\n".join(lines)
