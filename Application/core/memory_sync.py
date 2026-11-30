"""
core/memory_sync.py — the same IRA memory on every computer, with no server.

Point IRA at a folder you already sync (OneDrive, Dropbox, Google Drive,
iCloud Drive). Each computer writes ONE file there,
"IRA Sync/<computer>.json", holding:

  * its MEMORY.md and USER.md entries (core/memory store),
  * fingerprints of entries it has forgotten (so a "forget that" spreads too),
  * its saved skills (core/skills.py).

On every sync a computer rewrites only its own file and reads the others: new
entries are added through the normal memory store (same safety scan and size
limit as "remember that"), entries another computer forgot are removed here,
and missing skills are copied in. Because nobody writes anyone else's file,
the sync service never has to merge a conflict. Sync runs at startup and every
SYNC_MINUTES while IRA is open, or when asked ("sync my memory").

Nothing leaves your own synced folder; IRA has no server and no account.

Idea credit: folder-based memory sync with one file per computer follows
Jarvis by Eric Tech (github.com/EricTechPro/jarvis), based on Roamies by Ken
Kai. Independent Python implementation; no code was copied.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

APP_DIR = Path(__file__).resolve().parents[1]
STATE = APP_DIR / "Data" / "sync_state.json"
SUB = "IRA Sync"
SYNC_MINUTES = 15
MAX_TOMBSTONES = 500
TARGETS = ("memory", "user")

_lock = threading.Lock()
_timer_started = False


def _fp(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


def computer_name() -> str:
    raw = os.environ.get("COMPUTERNAME") or platform.node() or "this-pc"
    return re.sub(r"[^\w.-]", "_", raw)[:40] or "this-pc"


def _load_state(path: Path = STATE) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_state(state: dict, path: Path = STATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def candidate_folders() -> list[Path]:
    home = Path.home()
    found = []
    for env in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        v = os.environ.get(env)
        if v:
            found.append(Path(v))
    found += [home / "OneDrive", home / "Dropbox", home / "Google Drive" / "My Drive", home / "My Drive",
              home / "iCloudDrive", home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"]
    seen, out = set(), []
    for p in found:
        if p.is_dir() and str(p).lower() not in seen:
            seen.add(str(p).lower())
            out.append(p)
    return out


def _skills_snapshot(skills_root: Optional[Path]) -> dict:
    try:
        from core import skills
        return {s.slug: s.path.read_text(encoding="utf-8") for s in skills.all_skills(skills_root)}
    except Exception:
        return {}


def sync_once(folder: Path, store, *, me: Optional[str] = None, state_path: Path = STATE,
              skills_root: Optional[Path] = None) -> dict:
    """One round. `store` is a core.memory MemoryStore. Returns counts."""
    me = me or computer_name()
    shared = Path(folder) / SUB
    shared.mkdir(parents=True, exist_ok=True)
    state = _load_state(state_path)
    tomb: dict[str, list[str]] = {t: list(state.get("tombstones", {}).get(t, [])) for t in TARGETS}
    last: dict[str, list[str]] = state.get("last", {})
    added = removed = skills_in = 0

    for t in TARGETS:
        store._reload_target(t, skip_drift=True)
    current = {t: list(store._entries_for(t)) for t in TARGETS}

    # 1. What did *this* computer forget since the last round?
    for t in TARGETS:
        now_fps = {_fp(e) for e in current[t]}
        for fp in last.get(t, []):
            if fp not in now_fps and fp not in tomb[t]:
                tomb[t].append(fp)

    # 2. Bring in the other computers' changes.
    others = []
    for f in sorted(shared.glob("*.json")):
        if f.stem == me:
            continue
        try:
            others.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            continue
    for o in others:
        for t in TARGETS:
            their_tomb = set((o.get("tombstones") or {}).get(t, []))
            for e in list(store._entries_for(t)):
                if _fp(e) in their_tomb:
                    if store.remove(t, e).get("success"):
                        removed += 1
                        if _fp(e) not in tomb[t]:
                            tomb[t].append(_fp(e))
            mine_now = {_fp(e) for e in store._entries_for(t)}
            for e in (o.get(t) or []):
                if not isinstance(e, str) or not e.strip():
                    continue
                fp = _fp(e)
                if fp in mine_now or fp in tomb[t]:
                    continue
                if store.add(t, e).get("success"):
                    added += 1
                    mine_now.add(fp)
        for slug, text in (o.get("skills") or {}).items():
            try:
                from core import skills
                if not skills.find(slug, skills_root) and isinstance(text, str):
                    name, desc, body = skills.parse(text, slug)
                    skills.save(name or slug, desc, body, skills_root, overwrite=False)
                    skills_in += 1
            except Exception:
                continue

    # 3. Write our own file (atomically), and remember what we wrote.
    final = {t: list(store._entries_for(t)) for t in TARGETS}
    for t in TARGETS:
        tomb[t] = tomb[t][-MAX_TOMBSTONES:]
    mine = {"computer": me, "updated": datetime.now().isoformat(timespec="seconds"),
            **final, "tombstones": tomb, "skills": _skills_snapshot(skills_root)}
    tmp = shared / f".{me}.json.tmp"
    tmp.write_text(json.dumps(mine, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(shared / f"{me}.json")
    state.update({"tombstones": tomb, "last": {t: [_fp(e) for e in final[t]] for t in TARGETS},
                  "last_sync": mine["updated"]})
    _save_state(state, state_path)
    return {"added": added, "removed": removed, "skills": skills_in, "computers": len(others) + 1}


def configured_folder() -> Optional[Path]:
    folder = _load_state().get("folder")
    return Path(folder) if folder and Path(folder).is_dir() else None


def _store():
    from core.memory.memory_tool import get_memory_store
    return get_memory_store()


def sync_now() -> str:
    folder = configured_folder()
    if not folder:
        return "Memory sync is off. Say 'sync my memory through OneDrive' to turn it on."
    with _lock:
        r = sync_once(folder, _store())
    return (f"Memory synced with {r['computers'] - 1} other computer(s): {r['added']} new, "
            f"{r['removed']} forgotten, {r['skills']} skill(s) copied in.")


def _loop():
    while True:
        try:
            if configured_folder():
                print(f"[Sync] {sync_now()}")
        except Exception as e:
            print(f"[Sync] failed: {e}")
        time.sleep(SYNC_MINUTES * 60)


def start_background() -> None:
    """Called once at startup; does nothing until sync is turned on."""
    global _timer_started
    if _timer_started:
        return
    _timer_started = True
    threading.Thread(target=_loop, daemon=True, name="MemorySync").start()


def memory_sync_tool(parameters: dict | None = None, player=None, **_) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    try:
        if action == "setup":
            raw = str(params.get("folder") or "").strip()
            if raw:
                folder = Path(raw).expanduser()
            else:
                found = candidate_folders()
                if not found:
                    return "I couldn't find OneDrive, Dropbox or Google Drive. Tell me which synced folder to use."
                folder = found[0]
            if not folder.is_dir():
                return f"{folder} isn't a folder on this computer."
            state = _load_state()
            state["folder"] = str(folder)
            _save_state(state)
            start_background()
            return f"Memory sync is on through {folder}. " + sync_now()
        if action == "sync":
            return sync_now()
        if action == "off":
            state = _load_state()
            state.pop("folder", None)
            _save_state(state)
            return "Memory sync is off. Files already in the synced folder were left as they are."
        folder = configured_folder()
        if not folder:
            options = ", ".join(str(p) for p in candidate_folders()) or "none found"
            return f"Memory sync is off. Synced folders on this PC: {options}."
        last = _load_state().get("last_sync", "never")
        peers = [p.stem for p in (folder / SUB).glob("*.json") if p.stem != computer_name()]
        return f"Memory sync is on through {folder}; last sync {last}; other computers: {', '.join(peers) or 'none yet'}."
    except Exception as e:
        return f"Memory sync: {e}"


TOOL = {
    "name": "memory_sync",
    "description": (
        "Keep IRA's memory and skills the same on several computers through a folder the user already "
        "syncs (OneDrive, Dropbox, Google Drive). action=setup [folder] turns it on (finds OneDrive etc. "
        "if no folder is given); action=sync runs it now; action=status; action=off."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "status | setup | sync | off"},
            "folder": {"type": "STRING", "description": "setup: a synced folder path"},
        },
        "required": ["action"],
    },
    "handler": memory_sync_tool,
}
