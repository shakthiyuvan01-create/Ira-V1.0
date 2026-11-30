"""Knowledge Galaxy engine: notes → graph, ask-your-notes, and "remember that" captures.

Pure Python (standard library + IRA's existing provider chain), so it can be
tested without Qt. The galaxy window and voice commands sit on top of this.

  * scan()      reads every .md file in the notes folder into a graph:
                nodes (numeric id == index), grouped by folder, ~700-char excerpts,
                links when one note names another's title or they share [[wikilinks]].
  * ask()       scores notes by keyword overlap (title words weigh extra), sends the
                top 6 to IRA's LLM fallback chain, keeps a short per-session history,
                and returns {"answer", "nodes", "about_notes"}.
  * remember()  writes a real .md note into captures/ and returns the new node,
                its links and the most related existing node.

Settings and IRA's own captures live in Application/Data/Knowledge Galaxy
(ignored by Git).
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from collections import Counter
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
IRA_ROOT = APP_DIR.parent
DATA_DIR = APP_DIR / "Data" / "Knowledge Galaxy"
SETTINGS_PATH = DATA_DIR / "settings.json"

EXCERPT_CHARS = 700
MAX_NOTES = 2500
MAX_READ_CHARS = 60_000
TOP_K = 6
HISTORY_TURNS = 6

SKIP_DIRS = {".git", ".hg", ".svn", ".venv", "venv", "env", "node_modules", "__pycache__", "site-packages",
             "Runtime", ".obsidian", ".trash", "dist", "build", ".idea", ".vscode", ".pytest_cache"}
# Titles too generic to count as a "mention" of that note.
GENERIC_TITLES = {"readme", "index", "notes", "note", "todo", "changelog", "license", "contributing",
                  "agents", "claude", "summary", "guide", "docs", "untitled", "home", "about", "test", "tests"}
STOPWORDS = set("""a about above after again against all also am an and any are as at be because been before
being below between both but by can could did do does doing down during each few for from further had has have
having he her here hers herself him himself his how i if in into is it its itself just let me more most my
myself no nor not now of off on once only or other our ours ourselves out over own same she should so some such
than that the their theirs them themselves then there these they this those through to too under until up very
was we were what when where which while who whom why will with would you your yours yourself yourselves tell
know say said ira notes note please could would want need get got like one two also any thing things""".split())

WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
WORD_RE = re.compile(r"[a-z0-9][a-z0-9'+-]{1,}")
ALNUM_RE = re.compile(r"[a-z0-9]+")


# ── settings ──────────────────────────────────────────────────────────────
def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(**changes) -> dict:
    settings = load_settings()
    settings.update(changes)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    return settings


def butler_mode() -> bool:
    return bool(load_settings().get("butler_mode", False))


def default_notes_dir() -> Path:
    """The saved folder, else a common notes/Obsidian folder, else IRA's own docs."""
    saved = load_settings().get("notes_dir") or os.getenv("IRA_NOTES_DIR")
    if saved and Path(saved).is_dir():
        return Path(saved)
    home = Path.home()
    for candidate in (home / "Documents" / "Obsidian", home / "Obsidian", home / "Documents" / "Obsidian Vault",
                      home / "OneDrive" / "Documents" / "Obsidian", home / "Documents" / "Notes", home / "Notes",
                      home / "OneDrive" / "Documents" / "Notes"):
        if candidate.is_dir():
            return candidate
    return IRA_ROOT


def captures_dir(notes_dir: Path) -> Path:
    """captures/ inside the notes folder, unless that folder is IRA itself (then Data/)."""
    try:
        notes_dir.resolve().relative_to(IRA_ROOT.resolve())
        return DATA_DIR / "captures"
    except ValueError:
        return notes_dir / "captures"


# ── text helpers ──────────────────────────────────────────────────────────
def _label(path: Path) -> str:
    return re.sub(r"\s+", " ", path.stem.replace("_", " ").replace("-", " ")).strip() or path.stem


def _norm(title: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[_\-]+", " ", title)).strip().lower()


def tokens(text: str) -> list[str]:
    return [w.strip("'+-") for w in WORD_RE.findall(text.lower()) if w.strip("'+-") not in STOPWORDS]


def _excerpt(text: str) -> str:
    text = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.DOTALL)           # YAML front matter
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)                 # code blocks
    text = WIKILINK_RE.sub(lambda m: m.group(1), text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)                         # images
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)                     # links
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) <= EXCERPT_CHARS:
        return text
    cut = text[:EXCERPT_CHARS]
    space = cut.rfind(" ")
    return (cut[:space] if space > EXCERPT_CHARS * 0.8 else cut).rstrip() + "…"


# ── the index ─────────────────────────────────────────────────────────────
class NotesIndex:
    def __init__(self, notes_dir: Path | str | None = None):
        self.notes_dir = Path(notes_dir) if notes_dir else default_notes_dir()
        self.nodes: list[dict] = []
        self.links: list[dict] = []
        self._text: list[str] = []
        self._counts: list[Counter] = []
        self._title_tokens: list[set] = []
        self._df: Counter = Counter()
        # Per-note caches so linking and ranking never re-read or re-lower the text.
        self._lower: list[str] = []
        self._alnum: list[set] = []
        self._wiki: list[set] = []
        self._postings: dict[str, list[int]] = {}
        self._title_postings: dict[str, list[int]] = {}
        self._title_rx: dict[str, re.Pattern] = {}
        self._adj: dict[int, list[int]] | None = None
        self.history: list[dict] = []
        self.lock = threading.RLock()
        self.scan_seconds = 0.0

    # scanning
    def _files(self) -> list[Path]:
        roots = [self.notes_dir]
        caps = captures_dir(self.notes_dir)
        if caps.is_dir() and not str(caps.resolve()).startswith(str(self.notes_dir.resolve())):
            roots.append(caps)
        files: list[Path] = []
        for root in roots:
            for current, dirs, names in os.walk(root):
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
                for name in sorted(names):
                    if name.lower().endswith(".md"):
                        files.append(Path(current) / name)
                        if len(files) >= MAX_NOTES:
                            return files
        return files

    def _group(self, path: Path) -> str:
        if path.parent.name.lower() == "captures":
            return "captures"
        try:
            rel = path.parent.resolve().relative_to(self.notes_dir.resolve())
            return rel.as_posix() if rel.parts else self.notes_dir.name
        except ValueError:
            return path.parent.name

    def scan(self) -> dict:
        started = time.monotonic()
        with self.lock:
            self.nodes, self.links, self._text, self._counts, self._title_tokens = [], [], [], [], []
            self._df = Counter()
            self._lower, self._alnum, self._wiki = [], [], []
            self._postings, self._title_postings, self._adj = {}, {}, None
            for path in self._files():
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")[:MAX_READ_CHARS]
                except OSError:
                    continue
                self._add(path, text)
            self.links = self._build_links()
            self.scan_seconds = time.monotonic() - started
            return self.graph()

    def _add(self, path: Path, text: str) -> int:
        index = len(self.nodes)
        label = _label(path)
        self.nodes.append({"id": index, "label": label, "group": self._group(path),
                           "path": str(path), "excerpt": _excerpt(text)})
        self._text.append(text)
        counts = Counter(tokens(text))
        self._counts.append(counts)
        self._df.update(counts.keys())
        title_tokens = set(tokens(label))
        self._title_tokens.append(title_tokens)
        lowered = text.lower()
        self._lower.append(lowered)
        self._alnum.append(set(ALNUM_RE.findall(lowered)))
        self._wiki.append({_norm(m.group(1)) for m in WIKILINK_RE.finditer(text)})
        for w in counts:
            self._postings.setdefault(w, []).append(index)
        for w in title_tokens:
            self._title_postings.setdefault(w, []).append(index)
        self._adj = None
        return index

    def _wikilinks(self, i: int) -> set[str]:
        return self._wiki[i]

    def _title_regex(self, title: str) -> re.Pattern:
        rx = self._title_rx.get(title)
        if rx is None:
            rx = self._title_rx[title] = re.compile(
                r"(?<![a-z0-9])" + re.escape(title).replace(r"\ ", r"[\s_-]+") + r"(?![a-z0-9])")
        return rx

    def _links_for(self, indexes: list[int], candidates: range | list[int]) -> set[tuple[int, int]]:
        """Links between `indexes` and `candidates` (both directions)."""
        by_title: dict[str, list[int]] = {}
        for j in candidates:
            by_title.setdefault(_norm(self.nodes[j]["label"]), []).append(j)
        pairs: set[tuple[int, int]] = set()

        def add(a: int, b: int):
            if a != b:
                pairs.add((min(a, b), max(a, b)))

        mentionable = [t for t in by_title if len(t) >= 4 and t not in GENERIC_TITLES]
        # A title can only appear in a note whose words include all of the title's
        # words, so index titles by their longest word and run a title's regex only
        # on notes that pass that check (instead of one giant alternation per note).
        by_key: dict[str, list[tuple[str, set]]] = {}
        for t in mentionable:
            words = set(ALNUM_RE.findall(t))
            if words:
                by_key.setdefault(max(words, key=len), []).append((t, words))
        wiki: dict[str, list[int]] = {}
        for i in indexes:
            lowered, have = self._lower[i], self._alnum[i]
            for key in have.intersection(by_key):
                for t, words in by_key[key]:
                    if words <= have and self._title_regex(t).search(lowered):
                        for j in by_title[t]:
                            add(i, j)
            for target in self._wikilinks(i):
                for j in by_title.get(target, []):
                    add(i, j)
                wiki.setdefault(target, []).append(i)
        # Notes that share a [[wikilink]] are related; skip hub links shared by many notes.
        for i in indexes:
            for target in self._wikilinks(i):
                sharing = wiki.get(target, [])
                if len(indexes) == 1:
                    sharing = [j for j in candidates if target in self._wikilinks(j)]
                if 1 < len(sharing) <= 8:
                    for j in sharing:
                        add(i, j)
        # Reverse direction for a single new note: existing notes that mention its title.
        if len(indexes) == 1:
            new = indexes[0]
            title = _norm(self.nodes[new]["label"])
            if len(title) >= 4 and title not in GENERIC_TITLES:
                rx, words = self._title_regex(title), set(ALNUM_RE.findall(title))
                for j in candidates:
                    if j != new and words <= self._alnum[j] and rx.search(self._lower[j]):
                        add(new, j)
        return pairs

    def _build_links(self) -> list[dict]:
        everything = range(len(self.nodes))
        pairs = self._links_for(list(everything), everything)
        return [{"source": a, "target": b} for a, b in sorted(pairs)]

    def graph(self) -> dict:
        groups = sorted({n["group"] for n in self.nodes})
        return {"nodes": self.nodes, "links": self.links, "groups": groups,
                "root": str(self.notes_dir), "seconds": round(self.scan_seconds, 2)}

    # ranking
    def score(self, question: str) -> list[tuple[int, float]]:
        words = set(tokens(question))
        if not words or not self.nodes:
            return []
        total = len(self.nodes)
        scores: dict[int, float] = {}
        # Only notes that contain a query word can score, so walk the postings lists.
        for w in words:
            idf = math.log(1 + total / (1 + self._df.get(w, 0)))
            for i in self._postings.get(w, ()):
                scores[i] = scores.get(i, 0.0) + (1 + math.log(self._counts[i][w])) * idf
            for i in self._title_postings.get(w, ()):
                scores[i] = scores.get(i, 0.0) + 3.0 * idf
        ranked = [(i, s) for i, s in scores.items() if s > 0]
        ranked.sort(key=lambda pair: (-pair[1], pair[0]))
        return ranked

    def neighbors(self, index: int) -> list[int]:
        if self._adj is None or self._adj.get("_n") != len(self.links):
            adj: dict = {"_n": len(self.links)}
            for link in self.links:
                adj.setdefault(link["source"], []).append(link["target"])
                adj.setdefault(link["target"], []).append(link["source"])
            self._adj = adj
        return list(self._adj.get(index, ()))

    # ask-your-notes
    def ask(self, question: str, butler: bool | None = None, chat=None) -> dict:
        butler = butler_mode() if butler is None else butler
        with self.lock:
            top = self.score(question)[:TOP_K]
            context = []
            for rank, (i, _) in enumerate(top, 1):
                body = re.sub(r"\s+", " ", self._text[i]).strip()[:1600]
                context.append(f"[{rank}] {self.nodes[i]['label']} ({self.nodes[i]['group']})\n{body}")
        system = _system_prompt(butler)
        notes_block = "\n\n".join(context) if context else "(no notes matched this question)"
        messages = [{"role": "system", "content": system}]
        messages += self.history[-HISTORY_TURNS * 2:]
        messages.append({"role": "user", "content": f"NOTES:\n{notes_block}\n\nQUESTION: {question}"})
        chat = chat or _default_chat
        try:
            raw = chat(messages)
        except Exception as exc:
            return {"answer": f"I couldn't reach a language model just now ({exc}).", "nodes": [],
                    "about_notes": False, "error": True}
        answer, used, about = _parse_reply(raw)
        nodes = [top[n - 1][0] for n in (used or []) if 1 <= n <= len(top)]
        # Only guess sources when the model's reply couldn't be read as JSON (used is None).
        if used is None and about and top and not _admits_gap(answer):
            nodes = [i for i, _ in top[:3]]
        if not about:
            nodes = []
        self.history += [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
        self.history = self.history[-HISTORY_TURNS * 2:]
        return {"answer": answer, "nodes": nodes, "about_notes": about}

    # remember-that
    def remember(self, text: str) -> dict:
        text = re.sub(r"^\s*(?:ira\s*[,:]?\s*)?remember\s+(?:that\s+)?", "", text.strip(), flags=re.IGNORECASE)
        text = text.strip().rstrip(".") + "."
        if len(text) < 3:
            raise ValueError("there was nothing to remember")
        words = re.findall(r"[A-Za-z0-9']+", text)
        title = " ".join(words[:6]).strip() or "Capture"
        title = title[:1].upper() + title[1:]
        folder = captures_dir(self.notes_dir)
        folder.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r"[^A-Za-z0-9 _-]+", "", title).strip() or "Capture"
        path = folder / f"{stem}.md"
        n = 2
        while path.exists():
            path = folder / f"{stem} {n}.md"
            n += 1
        body = (f"# {title}\n\n{text[:1].upper() + text[1:]}\n\n"
                f"_Captured by IRA on {time.strftime('%Y-%m-%d %H:%M')}._\n")
        path.write_text(body, encoding="utf-8")
        with self.lock:
            existing = len(self.nodes)
            ranked = self.score(text)
            index = self._add(path, body)
            pairs = self._links_for([index], list(range(existing)))
            near = ranked[0][0] if ranked else None
            if near is not None:
                pairs.add((min(near, index), max(near, index)))
            new_links = [{"source": a, "target": b} for a, b in sorted(pairs)]
            self.links += new_links
        return {"node": self.nodes[index], "links": new_links, "near": near, "path": str(path), "title": title}


# ── LLM glue ──────────────────────────────────────────────────────────────
def _system_prompt(butler: bool) -> str:
    rules = (
        "You answer questions using ONLY the user's own notes given under NOTES. "
        "Answer in 2-3 short spoken sentences, plain text, no markdown, no lists. "
        "Never recite a note back; the note is already on screen. "
        "If the notes don't cover it, say so plainly instead of guessing. "
        "If the user is just making small talk, joking, or greeting you, reply briefly and set about_notes to false. "
        'Reply with ONLY a JSON object: {"answer": "...", "used": [numbers of the notes you relied on], '
        '"about_notes": true or false}.'
    )
    if butler:
        persona = (
            "You are a dry, impeccably polite British butler with a razor wit. Address the user as 'Yuvan' "
            "occasionally, not every sentence. One genuinely funny line beats three bland ones: give ONE witty "
            "sentence plus the facts. "
        )
    else:
        persona = "You are IRA, a warm, concise personal assistant. "
    return persona + rules


def _default_chat(messages: list[dict]) -> str:
    from core.providers import AI
    out = AI.chat(messages, max_tokens=1500, temperature=0.4)  # room for models that think first
    if not out or str(out).startswith("[AI error"):
        from core.llm_client import chat as fallback_chat
        system = messages[0]["content"]
        convo = "\n\n".join(f"{m['role'].upper()}: {m['content']}" for m in messages[1:])
        out = fallback_chat(convo, system=system, timeout=60)
    return str(out)


def _parse_reply(raw: str) -> tuple[str, list[int], bool]:
    raw = str(raw or "").strip()
    match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(0))
            answer = str(data.get("answer") or "").strip()
            used = [int(u) for u in data.get("used") or [] if str(u).strip().lstrip("[").rstrip("]").isdigit()]
            about = bool(data.get("about_notes", bool(used)))
            if answer:
                return answer, used, about
        except (ValueError, TypeError):
            pass
    # A reply cut off mid-JSON: salvage the answer text instead of reading out raw JSON.
    partial = re.search(r'"answer"\s*:\s*"((?:[^"\\]|\\.)*)', raw)
    if partial:
        answer = partial.group(1).replace('\\"', '"').replace("\\n", " ").strip()
        used = [int(n) for n in re.findall(r"\d+", (re.search(r'"used"\s*:\s*\[([^\]]*)', raw) or [None, ""])[1])]
        about = not re.search(r'"about_notes"\s*:\s*false', raw)
        if answer and not re.search(r"[.!?]$", answer):
            answer = re.sub(r"[,;:]?\s*\S*$", "", answer).rstrip() + "."
        return answer or "I have nothing to add.", used, about
    text = re.sub(r"```(?:json)?|```", "", raw).strip()
    used = [int(n) for n in re.findall(r"\[(\d)\]", text)]
    text = re.sub(r"\s*\[\d\]", "", text)
    return text or "I have nothing to add.", (used or None), True


def _admits_gap(answer: str) -> bool:
    return bool(re.search(r"\b(?:don'?t|do not|doesn'?t|does not|no)\b.{0,30}\b(?:cover|mention|say|contain|"
                          r"information|record|notes?)\b", answer.lower()))


# ── greetings and lines ───────────────────────────────────────────────────
def greeting(count: int, butler: bool | None = None) -> str:
    butler = butler_mode() if butler is None else butler
    hour = time.localtime().tm_hour
    part = "morning" if 5 <= hour < 12 else "afternoon" if hour < 17 else "evening"
    noun = "note" if count == 1 else "notes"
    if butler:
        return f"Good {part}, Yuvan. {count} {noun} indexed, all present and accounted for."
    return f"Good {part}. {count} {noun} indexed."


def remember_line(title: str, butler: bool | None = None) -> str:
    butler = butler_mode() if butler is None else butler
    if butler:
        return f"Filed under '{title}', Yuvan. Unlike most resolutions, this one is written down."
    return f"Saved to your notes as '{title}'."


_shared: NotesIndex | None = None
_shared_lock = threading.Lock()


def shared_index(notes_dir: str | Path | None = None, rescan: bool = False) -> NotesIndex:
    """One index per IRA session; history lives on it."""
    global _shared
    with _shared_lock:
        wanted = Path(notes_dir) if notes_dir else None
        if _shared is None or (wanted and wanted.resolve() != _shared.notes_dir.resolve()):
            _shared = NotesIndex(wanted)
            _shared.scan()
        elif rescan:
            _shared.scan()
        return _shared


def read_only_roots() -> list[Path]:
    """Folders in the notes folder that file tools must never change (the second brain's _raw)."""
    try:
        from core.second_brain import read_only_roots as _roots
        return _roots()
    except Exception:
        return []
