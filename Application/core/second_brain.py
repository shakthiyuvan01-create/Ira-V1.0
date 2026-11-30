"""
core/second_brain.py — your notes folder as IRA's working memory.

The Knowledge Galaxy already reads a notes folder (an Obsidian vault or any
folder of .md files). This module gives that folder a shape IRA works from:

    your-notes/
    ├── AGENTS.md          read at the start of every conversation: who you are,
    │                      how you like answers, rules for IRA
    ├── _context/index.md  the current picture: projects, people, priorities
    ├── _raw/              evidence (exports, transcripts, clippings).
    │                      IRA reads and cites it, but NEVER changes it.
    ├── _research/         where IRA saves what it writes for you
    └── projects/index.md

"IRA, set up my second brain" creates the missing pieces (never overwrites).
After that, AGENTS.md and _context/index.md ride in IRA's system prompt, the
_raw folder is read-only to every file tool (core/safety.py), and "save that
as research" writes a dated note into _research/.

Idea credit: the second-brain layout (AGENTS.md first, _context, read-only
_raw, outputs in _research) follows Jarvis by Eric Tech
(github.com/EricTechPro/jarvis), based on Roamies by Ken Kai. Independent
Python implementation; no code was copied.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Optional

AGENTS_CAP = 4000
CONTEXT_CAP = 3000

AGENTS_TEMPLATE = """# AGENTS.md

Rules IRA reads at the start of every conversation. Edit freely.

## About me
- Name:
- What I work on:
- How I like answers: short, spoken, no jargon

## Rules
- Read _context first.
- Cite _raw, never edit it.
- Put anything you write for me in _research.
- Ask before deleting or sending anything.
"""

CONTEXT_TEMPLATE = """# Context

The current picture. Keep it short; IRA reads it every time.

## Now
-

## People
-

## Priorities this week
-
"""

PROJECTS_TEMPLATE = """# Projects

| Project | Status | Notes |
| --- | --- | --- |
"""


def notes_dir() -> Optional[Path]:
    """The user's chosen notes folder, or None when it is IRA's own folder."""
    try:
        from core.knowledge_notes import IRA_ROOT, default_notes_dir
        folder = default_notes_dir()
    except Exception:
        return None
    try:
        folder.resolve().relative_to(IRA_ROOT.resolve())
        return None  # IRA's own docs are not anyone's second brain
    except ValueError:
        return folder if folder.is_dir() else None


def _find(folder: Path, *names: str) -> Optional[Path]:
    for name in names:
        p = folder / name
        if p.is_file():
            return p
    # Windows and Obsidian users mix case freely.
    lower = {n.lower() for n in names}
    try:
        for p in folder.iterdir():
            if p.is_file() and p.name.lower() in lower:
                return p
    except OSError:
        pass
    return None


def _read_capped(path: Optional[Path], cap: int) -> str:
    if not path:
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if len(text) > cap:
        text = text[:cap].rsplit("\n", 1)[0] + "\n… (cut; ask to read the rest)"
    return text


def read_only_roots(folder: Optional[Path] = None) -> list[Path]:
    folder = folder or notes_dir()
    if not folder:
        return []
    roots = [folder / "_raw"]
    try:
        from core.knowledge_notes import load_settings
        for extra in load_settings().get("raw_dirs") or []:
            roots.append(Path(extra))
    except Exception:
        pass
    return roots


def context_block(folder: Optional[Path] = None) -> str:
    """The system-prompt block, or '' when there is no second brain."""
    folder = folder or notes_dir()
    if not folder:
        return ""
    agents = _read_capped(_find(folder, "AGENTS.md", "CLAUDE.md"), AGENTS_CAP)
    context_dir = folder / "_context"
    context = _read_capped(_find(context_dir, "index.md") if context_dir.is_dir() else None, CONTEXT_CAP)
    if not agents and not context:
        return ""
    parts = [f"=== SECOND BRAIN ({folder}) ===",
             "The user's notes folder is your working memory. Follow its AGENTS.md. "
             "Files in _raw are evidence: quote and cite them, never change them. "
             "Save anything you write for the user with second_brain action=save_research. "
             "Use knowledge_galaxy to search the notes."]
    if agents:
        parts += ["--- AGENTS.md ---", agents]
    if context:
        parts += ["--- _context/index.md ---", context]
    return "\n".join(parts)


def setup(folder: Optional[Path | str] = None) -> list[str]:
    """Create the missing pieces. Returns what was created; never overwrites."""
    root = Path(folder).expanduser() if folder else notes_dir()
    if not root:
        raise ValueError("Choose a notes folder first (say 'use D:\\Notes as my notes folder').")
    root.mkdir(parents=True, exist_ok=True)
    made: list[str] = []
    for d in ("_context", "_raw", "_research", "projects"):
        p = root / d
        if not p.exists():
            p.mkdir(parents=True)
            made.append(d + "/")
    files = {"AGENTS.md": AGENTS_TEMPLATE, "_context/index.md": CONTEXT_TEMPLATE,
             "projects/index.md": PROJECTS_TEMPLATE}
    for rel, body in files.items():
        p = root / rel
        if rel == "AGENTS.md" and _find(root, "AGENTS.md", "CLAUDE.md"):
            continue
        if not p.exists():
            p.write_text(body, encoding="utf-8")
            made.append(rel)
    if folder:
        try:
            from core.knowledge_notes import save_settings
            save_settings(notes_dir=str(root))
        except Exception:
            pass
    return made


def _slug(text: str) -> str:
    s = re.sub(r"[^\w\s-]", "", str(text or "").lower()).strip()
    return re.sub(r"[\s_-]+", "-", s)[:60].strip("-") or "note"


def save_research(title: str, content: str, folder: Optional[Path] = None) -> Path:
    root = folder or notes_dir()
    if not root:
        raise ValueError("There is no second brain folder yet.")
    out_dir = root / "_research"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d")
    path = out_dir / f"{stamp}-{_slug(title)}.md"
    n = 2
    while path.exists():
        path = out_dir / f"{stamp}-{_slug(title)}-{n}.md"
        n += 1
    body = f"# {title.strip() or 'Research'}\n\n_Saved by IRA, {datetime.now():%d %b %Y %H:%M}_\n\n{content.strip()}\n"
    path.write_text(body, encoding="utf-8")
    return path


def second_brain(parameters: dict | None = None, player=None, **_) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    try:
        if action == "setup":
            made = setup(params.get("folder") or None)
            root = Path(params["folder"]).expanduser() if params.get("folder") else notes_dir()
            if not made:
                return f"Your second brain in {root} already has everything."
            return (f"Set up your second brain in {root}: created {', '.join(made)}. "
                    "Fill in AGENTS.md with who you are and how you like answers.")
        if action == "save_research":
            path = save_research(str(params.get("title") or "Research"), str(params.get("content") or ""))
            return f"Saved to {path.name} in _research."
        if action == "read_context":
            block = context_block()
            return block or "There's no AGENTS.md or _context/index.md in your notes folder yet."
        root = notes_dir()
        if not root:
            return ("No notes folder is set, so there's no second brain yet. Say 'set up my second brain in "
                    "<folder>' to make one.")
        has = [n for n in ("AGENTS.md", "_context", "_raw", "_research") if (root / n).exists()]
        return f"Your second brain is {root}. It has: {', '.join(has) or 'none of the usual parts yet'}."
    except Exception as e:
        return f"Second brain: {e}"


TOOL = {
    "name": "second_brain",
    "description": (
        "The user's notes folder as IRA's working memory (AGENTS.md, _context, read-only _raw, "
        "_research). action=setup [folder] creates the layout without overwriting; "
        "action=save_research (title, content) saves something you wrote for the user as a dated "
        "note in _research; action=read_context shows AGENTS.md and _context/index.md; "
        "action=status says where it is."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "status | setup | save_research | read_context"},
            "folder": {"type": "STRING", "description": "setup: the notes folder to use"},
            "title": {"type": "STRING", "description": "save_research: title"},
            "content": {"type": "STRING", "description": "save_research: markdown body"},
        },
        "required": ["action"],
    },
    "handler": second_brain,
}
