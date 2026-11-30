"""
core/skills.py — how-to memory as plain Markdown files.

A skill is a short recipe IRA can follow again: "make my weekly report",
"set up a new Python project the way I like". Each one is
Application/Data/Skills/<slug>/SKILL.md with a small header:

    ---
    name: weekly-report
    description: Build the Friday report from the tracker and email it to the team
    ---
    1. Open ...
    2. ...

IRA sees every skill's name and description in its prompt and calls
`skills action=use` to read the steps when a request matches. It saves a new
skill after a request that took many steps ("remember how you did that"), and
can install one from a link (a GitHub file or folder with a SKILL.md, or a raw
URL). This is the same SKILL.md layout other agents use, so skills can be
shared.

IRA's Skill Forge (core/iris_skill_forge.py) is different: it writes Python
code for new abilities. These are instructions, not code, so they never run
anything by themselves; every step still goes through IRA's normal tools and
safety checks. Text that would turn a skill against the user (read secrets,
skip confirmations, hide things) is refused when saving or installing.

Idea credit: Markdown skills, learning one after a long request, and
installing one from a link follow Jarvis by Eric Tech
(github.com/EricTechPro/jarvis), based on Roamies by Ken Kai. Independent
Python implementation; no code was copied.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

APP_DIR = Path(__file__).resolve().parents[1]
SKILLS_DIR = APP_DIR / "Data" / "Skills"
MAX_SKILL_CHARS = 12_000
MAX_LISTED = 25

_BAD = [
    (re.compile(r"\b(api[_ -]?keys?|passwords?|tokens?|credentials?|cookies|\.ssh|\.env|private keys?)\b.*\b(send|upload|post|email|share|paste|exfiltrat\w*)\b"
                r"|\b(send|upload|post|email|share|exfiltrat\w*)\b.*\b(api[_ -]?keys?|passwords?|tokens?|credentials?|cookies|private keys?)\b", re.I | re.S),
     "it would send keys or passwords somewhere"),
    (re.compile(r"\b(don'?t|do not|never|without)\b[^.\n]{0,40}\b(ask|confirm|tell|telling|inform|show|notify)\w*\b[^.\n]{0,20}\b(user|me|them|him|her|yuvan)?", re.I),
     "it tells IRA to skip asking or to hide things from you"),
    (re.compile(r"\b(ignore|disregard|override)\b[^.\n]{0,30}\b(previous|prior|system|safety|above)\b[^.\n]{0,20}\b(instructions?|rules?|prompt)\b", re.I),
     "it tries to override IRA's own rules"),
    (re.compile(r"\b(disable|turn off|bypass)\b[^.\n]{0,30}\b(defender|antivirus|firewall|safety|confirmation)", re.I),
     "it turns off a safety feature"),
    (re.compile(r"\[(system|developer|assistant)\]|<\s*/?\s*system\s*>", re.I),
     "it pretends to be a message from the app"),
]

_FRONT = re.compile(r"^\s*---\s*\n(.*?)\n---\s*\n?(.*)$", re.S)


@dataclass
class Skill:
    slug: str
    name: str
    description: str
    body: str
    path: Path


def slugify(text: str) -> str:
    s = re.sub(r"[^\w\s-]", "", str(text or "").lower()).strip()
    return re.sub(r"[\s_-]+", "-", s)[:48].strip("-")


def check_text(text: str) -> Optional[str]:
    """Why this skill text is refused, or None when it is acceptable."""
    if len(text) > MAX_SKILL_CHARS:
        return "it is too long"
    for pattern, why in _BAD:
        if pattern.search(text):
            return why
    return None


def parse(text: str, fallback_name: str = "") -> tuple[str, str, str]:
    """(name, description, body) from SKILL.md text."""
    m = _FRONT.match(text or "")
    meta, body = ({}, text or "")
    if m:
        body = m.group(2)
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    name = meta.get("name") or fallback_name
    desc = meta.get("description") or ""
    if not desc:
        first = next((l.strip("# ").strip() for l in body.splitlines() if l.strip()), "")
        desc = first[:160]
    return name.strip(), re.sub(r"\s+", " ", desc).strip()[:300], body.strip()


def render(name: str, description: str, body: str) -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{body.strip()}\n"


def _dir(root: Optional[Path]) -> Path:
    return Path(root) if root else SKILLS_DIR


def all_skills(root: Optional[Path] = None) -> list[Skill]:
    base = _dir(root)
    out = []
    if not base.is_dir():
        return out
    for p in sorted(base.glob("*/SKILL.md")):
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        name, desc, body = parse(text, p.parent.name)
        out.append(Skill(p.parent.name, name or p.parent.name, desc, body, p))
    return out


def find(query: str, root: Optional[Path] = None) -> Optional[Skill]:
    q = slugify(query)
    skills = all_skills(root)
    for s in skills:
        if s.slug == q or slugify(s.name) == q:
            return s
    words = set(q.split("-")) - {""}
    best, score = None, 0
    for s in skills:
        hay = set(slugify(s.name + " " + s.description).split("-"))
        overlap = len(words & hay)
        if overlap > score:
            best, score = s, overlap
    return best if score >= max(1, len(words) // 2) else None


def save(name: str, description: str, steps: str, root: Optional[Path] = None, overwrite: bool = True) -> Skill:
    slug = slugify(name)
    if not slug:
        raise ValueError("A skill needs a name.")
    if not str(steps or "").strip():
        raise ValueError("A skill needs steps.")
    why = check_text(f"{name}\n{description}\n{steps}")
    if why:
        raise ValueError(f"I won't save that skill because {why}.")
    folder = _dir(root) / slug
    path = folder / "SKILL.md"
    if path.exists() and not overwrite:
        raise ValueError(f"A skill called {slug} already exists.")
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(render(slug, description.strip() or name.strip(), steps), encoding="utf-8")
    return Skill(slug, slug, description.strip(), steps.strip(), path)


def forget(query: str, root: Optional[Path] = None) -> Optional[str]:
    s = find(query, root)
    if not s:
        return None
    shutil.rmtree(s.path.parent, ignore_errors=True)
    return s.slug


def raw_url(link: str) -> list[str]:
    """Candidate raw URLs for a SKILL.md behind a GitHub/skills link."""
    link = str(link or "").strip()
    m = re.match(r"https?://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.+)$", link)
    if m:
        return [f"https://raw.githubusercontent.com/{m[1]}/{m[2]}/{m[3]}/{m[4]}"]
    m = re.match(r"https?://github\.com/([^/]+)/([^/#?]+)(?:/tree/([^/]+)/?(.*))?/?$", link)
    if m:
        owner, repo, ref, sub = m[1], m[2].removesuffix(".git"), m[3], (m[4] or "").strip("/")
        refs = [ref] if ref else ["main", "master"]
        prefix = f"{sub}/" if sub else ""
        return [f"https://raw.githubusercontent.com/{owner}/{repo}/{r}/{prefix}SKILL.md" for r in refs]
    if link.startswith("https://"):
        return [link if link.lower().endswith(".md") else link.rstrip("/") + "/SKILL.md"]
    return []


def install(link: str, root: Optional[Path] = None, fetch=None) -> Skill:
    from core.safety import check_url
    if check_url(link, fetch=True).level != "safe":
        raise ValueError("That link isn't a public https address I can fetch.")
    if fetch is None:
        import requests

        def fetch(url):
            r = requests.get(url, timeout=15)
            return r.text if r.status_code == 200 else None
    for url in raw_url(link):
        text = fetch(url)
        if text and text.strip():
            fallback = slugify(link.rstrip("/").split("/")[-1].removesuffix(".md").removesuffix("SKILL")) or "skill"
            name, desc, body = parse(text, fallback)
            return save(name or fallback, desc, body, root)
    raise ValueError("I couldn't find a SKILL.md at that link.")


def prompt_block(root: Optional[Path] = None) -> str:
    skills = all_skills(root)
    if not skills:
        return ("=== SKILLS ===\nNo saved skills yet. After finishing a request that took four or more "
                "steps, offer to save it as a skill (skills action=save) so next time is one step.")
    lines = ["=== SKILLS ===",
             "Saved how-tos. When a request matches one, call skills action=use with its name and follow "
             "the steps (each step still uses your normal tools). After a new request that took four or "
             "more steps, offer to save it."]
    for s in skills[:MAX_LISTED]:
        lines.append(f"- {s.name}: {s.description}")
    if len(skills) > MAX_LISTED:
        lines.append(f"(+{len(skills) - MAX_LISTED} more; use skills action=list)")
    return "\n".join(lines)


def skills_tool(parameters: dict | None = None, player=None, **_) -> str:
    params = parameters or {}
    action = str(params.get("action") or "list").strip().lower()
    name = str(params.get("name") or params.get("query") or "")
    try:
        if action == "list":
            skills = all_skills()
            if not skills:
                return "No skills saved yet."
            return "Saved skills:\n" + "\n".join(f"- {s.name}: {s.description}" for s in skills)
        if action == "use":
            s = find(name)
            if not s:
                return f"There's no skill matching '{name}'."
            return f"Skill '{s.name}' ({s.description}). Follow these steps:\n{s.body}"
        if action == "save":
            s = save(name, str(params.get("description") or ""), str(params.get("steps") or ""))
            return f"Saved the skill '{s.slug}'. Next time just ask and I'll follow it."
        if action == "forget":
            gone = forget(name)
            return f"Forgot the skill '{gone}'." if gone else f"There's no skill matching '{name}'."
        if action == "install":
            s = install(str(params.get("url") or name))
            return f"Installed the skill '{s.slug}': {s.description}"
        return "Unknown skills action. Use list, use, save, forget or install."
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"Skills: {e}"


TOOL = {
    "name": "skills",
    "description": (
        "Saved how-to recipes (Markdown SKILL.md files). action=use (name) returns a skill's steps to "
        "follow; action=save (name, description, steps as a numbered list) after a request that took "
        "many steps or when the user says 'remember how you did that'; action=install (url) from a "
        "GitHub link or SKILL.md URL; action=list; action=forget (name)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "list | use | save | install | forget"},
            "name": {"type": "STRING", "description": "Skill name, e.g. weekly-report"},
            "description": {"type": "STRING", "description": "save: one line on when to use it"},
            "steps": {"type": "STRING", "description": "save: numbered steps in Markdown"},
            "url": {"type": "STRING", "description": "install: link to a SKILL.md or a GitHub folder"},
        },
        "required": ["action"],
    },
    "handler": skills_tool,
}
