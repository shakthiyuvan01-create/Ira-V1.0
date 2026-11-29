"""Local ready-to-use IRA tools: shopping lists, quizzes, guides and disk maps."""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import threading
import webbrowser
from datetime import datetime
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "Data" / "Ready Plugins"
STATE_FILE = DATA_DIR / "state.json"
_LOCK = threading.RLock()


def _read_state() -> dict:
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_state(state: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temporary = STATE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, STATE_FILE)


def _shopping(action: str, params: dict) -> str:
    item = str(params.get("item", "")).strip()
    with _LOCK:
        state = _read_state()
        items = state.setdefault("shopping_list", [])
        if action == "shopping_add":
            if not item:
                return "Tell me the item to add."
            existing = next((x for x in items if x.get("name", "").casefold() == item.casefold()), None)
            if existing:
                return f"{item} is already on the shopping list."
            items.append({"name": item[:160], "checked": False, "added": datetime.now().isoformat(timespec="seconds")})
            _write_state(state)
            return f"Added {item} to your shopping list."
        if action == "shopping_list":
            if not items:
                return "Your shopping list is empty."
            return "Shopping list:\n" + "\n".join(
                f"{'[x]' if row.get('checked') else '[ ]'} {row.get('name', '')}"
                for row in items
            )
        if action == "shopping_remove":
            if not item:
                return "Tell me which item to remove."
            updated = [row for row in items if row.get("name", "").casefold() != item.casefold()]
            if len(updated) == len(items):
                return f"I couldn't find {item} on the shopping list."
            state["shopping_list"] = updated
            _write_state(state)
            return f"Removed {item} from your shopping list."
        if action == "shopping_check":
            if not item:
                return "Tell me which item you bought."
            for row in items:
                if row.get("name", "").casefold() == item.casefold():
                    row["checked"] = not row.get("checked", False)
                    _write_state(state)
                    status = "checked off" if row["checked"] else "put back on the list"
                    return f"{item} {status}."
            return f"I couldn't find {item} on the shopping list."
        if action == "shopping_clear":
            if not items:
                return "Your shopping list is already empty."
            state["shopping_list"] = []
            _write_state(state)
            return "Cleared the shopping list."
    return "Unknown shopping-list action."


def _quiz_start(params: dict) -> str:
    topic = str(params.get("topic", "")).strip()
    if not topic:
        return "Tell me a quiz topic first."
    count = max(1, min(int(params.get("count", 5)), 10))
    difficulty = str(params.get("difficulty", "medium")).strip().lower()
    if difficulty not in {"easy", "medium", "hard"}:
        difficulty = "medium"
    try:
        from core.providers import AI
        quiz = AI.generate_json(
            prompt=(
                f"Create {count} multiple-choice questions about {topic!r} at {difficulty} difficulty. "
                "Return JSON only: {\"questions\":[{\"question\":\"...\",\"options\":[\"A. ...\",\"B. ...\",\"C. ...\",\"D. ...\"],\"answer\":\"A\",\"explanation\":\"...\"}]}. "
                "Use exactly four options and set answer to one letter A, B, C, or D."
            ),
            system="Write accurate educational quizzes. Keep answers out of the question text.",
            max_tokens=2500,
            retries=1,
        )
    except Exception as exc:
        return f"I couldn't create a quiz right now: {exc}"
    questions = quiz.get("questions", []) if isinstance(quiz, dict) else []
    questions = [q for q in questions if isinstance(q, dict) and q.get("question") and isinstance(q.get("options"), list)][:count]
    if not questions:
        return "The AI provider didn't return a usable quiz. Try again with a shorter topic."
    with _LOCK:
        state = _read_state()
        state["active_quiz"] = {
            "topic": topic[:160], "questions": questions, "index": 0,
            "score": 0, "answered": 0, "started": datetime.now().isoformat(timespec="seconds"),
        }
        _write_state(state)
    return _show_question(topic, questions[0], 1, len(questions))


def _show_question(topic: str, question: dict, number: int, total: int) -> str:
    options = "\n".join(str(option) for option in question.get("options", [])[:4])
    return f"Quiz: {topic} · Question {number}/{total}\n{question.get('question', '')}\n{options}\n\nReply with A, B, C or D."


def _quiz_answer(params: dict) -> str:
    answer = str(params.get("answer", "")).strip().upper()
    if answer[:1] not in {"A", "B", "C", "D"}:
        return "Choose A, B, C or D."
    with _LOCK:
        state = _read_state()
        quiz = state.get("active_quiz")
        if not isinstance(quiz, dict) or not quiz.get("questions"):
            return "There isn't an active quiz. Start one with a topic first."
        index = int(quiz.get("index", 0))
        questions = quiz["questions"]
        if index >= len(questions):
            return f"Quiz complete: {quiz.get('score', 0)}/{len(questions)} correct."
        question = questions[index]
        correct = str(question.get("answer", "")).strip().upper()[:1]
        correct_text = str(question.get("explanation", "")).strip()
        if answer[:1] == correct:
            quiz["score"] = int(quiz.get("score", 0)) + 1
            feedback = "Correct."
        else:
            feedback = f"Not quite. The answer is {correct}."
        quiz["answered"] = index + 1
        quiz["index"] = index + 1
        _write_state(state)
        if correct_text:
            feedback += " " + correct_text
        if quiz["index"] >= len(questions):
            return f"{feedback}\n\nQuiz complete: {quiz.get('score', 0)}/{len(questions)} correct."
        return feedback + "\n\n" + _show_question(
            quiz.get("topic", "Quiz"), questions[quiz["index"]], quiz["index"] + 1, len(questions)
        )


def _build_guide(params: dict, player=None) -> str:
    subject = str(params.get("topic", "")).strip()
    if not subject:
        return "Tell me what you want a build guide for."
    detail = str(params.get("details", "")).strip()
    try:
        from core.providers import AI
        guide = AI.generate(
            prompt=(
                f"Write a clear, practical build guide for: {subject}\n"
                f"Constraints and materials: {detail or 'Ask the reader to verify tools and materials before starting.'}\n"
                "Include purpose, materials, numbered steps, checks after each stage, and troubleshooting. "
                "Flag electrical, heat, chemical, or other high-risk steps and tell the reader to follow manufacturer guidance."
            ),
            system="Write useful, accurate how-to guides. Do not invent certifications or claim a procedure is risk-free.",
            max_tokens=5000,
            temperature=0.4,
        )
    except Exception as exc:
        return f"I couldn't create the guide right now: {exc}"
    if not guide or guide.startswith("[AI error:"):
        return guide or "The configured AI providers did not return a guide."
    slug = re.sub(r"[^a-z0-9]+", "-", subject.lower()).strip("-")[:48] or "build-guide"
    guide_dir = BASE_DIR / "Data" / "Build Guides"
    guide_dir.mkdir(parents=True, exist_ok=True)
    target = guide_dir / f"{slug}.md"
    target.write_text(f"# {subject}\n\n{guide.strip()}\n", encoding="utf-8")
    if player and hasattr(player, "show_content"):
        player.show_content("BUILD GUIDE", guide[:50000])
    return f"Build guide created: {target}"


def _dir_size(path: Path, limit: int = 30000) -> tuple[int, bool]:
    total = 0
    count = 0
    limited = False
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    count += 1
                    if count > limit:
                        limited = True
                        return total, limited
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total, limited


def _disk_map(params: dict) -> str:
    raw = str(params.get("path", "home")).strip().strip('"')
    target = Path.home() if raw.casefold() in {"", "home", "user"} else Path(os.path.expandvars(os.path.expanduser(raw)))
    if not target.exists() or not target.is_dir():
        return f"I couldn't open that folder: {target}"
    rows = []
    limited = False
    try:
        for child in target.iterdir():
            try:
                size, hit_limit = _dir_size(child) if child.is_dir() and not child.is_symlink() else (child.stat().st_size, False)
                rows.append((size, child.name, child.is_dir()))
                limited = limited or hit_limit
            except OSError:
                continue
    except OSError as exc:
        return f"I couldn't read that folder: {exc}"
    rows.sort(reverse=True)
    rows = rows[:40]
    if not rows:
        return f"There are no readable items in {target}."
    total = sum(size for size, _name, _is_dir in rows)
    used, capacity, free = shutil.disk_usage(target)
    scale = max((size for size, _name, _is_dir in rows), default=1) or 1
    bars = []
    for size, name, is_dir in rows:
        width = max(2, int(size / scale * 100))
        bars.append(
            f"<tr><td>{html.escape(name)}</td><td>{'Folder' if is_dir else 'File'}</td>"
            f"<td>{size / (1024 ** 3):.2f} GB</td><td><div class='bar' style='width:{width}%'></div></td></tr>"
        )
    report = DATA_DIR / "disk-map.html"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(
        "<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
        "<title>IRA Disk Map</title><style>body{font:15px Segoe UI,Arial;background:#071014;color:#e6f0f2;margin:40px}"
        "h1{font-size:24px}small,.muted{color:#96aab2}table{width:100%;border-collapse:collapse;margin-top:22px}"
        "th,td{text-align:left;padding:12px;border-bottom:1px solid #20343a}th{color:#52c8ee}.bar{height:9px;"
        "background:linear-gradient(90deg,#08c984,#19b8df);border-radius:8px;min-width:3px}"
        ".stats{display:flex;gap:24px;margin-top:18px}.card{padding:16px;border:1px solid #20343a;"
        "border-radius:12px;background:#101b20}</style></head><body>"
        f"<h1>IRA Disk Map</h1><div class='muted'>{html.escape(str(target))}</div>"
        f"<div class='stats'><div class='card'>Drive used<br><b>{used / (1024 ** 3):.1f} GB</b></div>"
        f"<div class='card'>Free space<br><b>{free / (1024 ** 3):.1f} GB</b></div>"
        f"<div class='card'>Mapped items<br><b>{len(rows)} · {total / (1024 ** 3):.1f} GB</b></div></div>"
        "<table><thead><tr><th>Name</th><th>Type</th><th>Size</th><th>Relative size</th></tr></thead><tbody>"
        + "".join(bars)
        + "</tbody></table>"
        + ("<p class='muted'>Scan stopped at the 30,000-entry safety limit for a folder.</p>" if limited else "")
        + "</body></html>",
        encoding="utf-8",
    )
    webbrowser.open(report.resolve().as_uri())
    note = f"Disk map opened in your browser. Report: {report}\nDrive: {used / (1024 ** 3):.1f} GB used, {free / (1024 ** 3):.1f} GB free."
    if limited:
        note += " Some folder scans reached the entry limit."
    return note


def ira_plugins(parameters=None, player=None, **_kwargs) -> str:
    params = parameters or {}
    action = str(params.get("action", "")).strip().lower()
    if action.startswith("shopping_"):
        return _shopping(action, params)
    if action == "quiz_start":
        return _quiz_start(params)
    if action == "quiz_answer":
        return _quiz_answer(params)
    if action == "build_guide":
        return _build_guide(params, player=player)
    if action == "disk_map":
        return _disk_map(params)
    return "Choose shopping_add, shopping_list, shopping_remove, shopping_check, shopping_clear, quiz_start, quiz_answer, build_guide, or disk_map."


TOOL = {
    "name": "ira_plugins",
    "description": "Ready-to-use IRA tools: persistent shopping lists, interactive quizzes, generated build guides, and a visual local disk map.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "shopping_add | shopping_list | shopping_remove | shopping_check | shopping_clear | quiz_start | quiz_answer | build_guide | disk_map"},
            "item": {"type": "STRING", "description": "Shopping-list item"},
            "topic": {"type": "STRING", "description": "Quiz topic or build-guide subject"},
            "details": {"type": "STRING", "description": "Optional materials, constraints or context for a build guide"},
            "answer": {"type": "STRING", "description": "A, B, C or D for the active quiz question"},
            "count": {"type": "INTEGER", "description": "Number of quiz questions (1 to 10)"},
            "difficulty": {"type": "STRING", "description": "easy | medium | hard"},
            "path": {"type": "STRING", "description": "Folder to map; defaults to the user's home folder"},
        },
        "required": ["action"],
    },
    "handler": ira_plugins,
}
