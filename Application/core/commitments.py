"""
core/commitments.py — IRA keeps track of the reminders it sets.

Before this, `reminder` handed a one-off job to Windows Task Scheduler and
forgot about it, so IRA couldn't say what's on today, and "snooze that" had
nothing to act on. Now every reminder is also written to
Application/Data/commitments.json (local only):

  * "what are my reminders today?"         → list
  * "snooze it 10 minutes" / "move it to tomorrow"  → snooze the one that just
    went off (or a named one): a new reminder is scheduled, the old one marked
  * "I did it" / "cancel the dentist reminder"      → done / cancel
  * the first conversation of the day starts with what's due today
    (prompt_block(), read by main.py's system prompt)

Idea credit: commitments with snooze and the morning start follow Jarvis by
Eric Tech (github.com/EricTechPro/jarvis), based on Roamies by Ken Kai.
Independent Python implementation; no code was copied.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

APP_DIR = Path(__file__).resolve().parents[1]
STORE = APP_DIR / "Data" / "commitments.json"
JUST_FIRED_MINUTES = 45
KEEP_DAYS = 30

_lock = threading.Lock()


# ── store ─────────────────────────────────────────────────────────────────
def _load(path: Path = STORE) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save(items: list[dict], path: Path = STORE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _prune(items: list[dict], now: datetime) -> list[dict]:
    cutoff = now - timedelta(days=KEEP_DAYS)
    return [i for i in items if _due(i) >= cutoff or i.get("status") == "open"]


def _due(item: dict) -> datetime:
    try:
        return datetime.fromisoformat(item["due"])
    except Exception:
        return datetime.min


def add(message: str, due: datetime, task_name: str = "", path: Path = STORE) -> dict:
    item = {"id": uuid.uuid4().hex[:6], "message": message.strip()[:200], "due": due.isoformat(timespec="minutes"),
            "status": "open", "task": task_name, "created": datetime.now().isoformat(timespec="minutes")}
    with _lock:
        items = _prune(_load(path), datetime.now())
        items.append(item)
        _save(items, path)
    return item


def _update(item_id: str, path: Path = STORE, **changes) -> Optional[dict]:
    with _lock:
        items = _load(path)
        for i in items:
            if i.get("id") == item_id:
                i.update(changes)
                _save(items, path)
                return i
    return None


def all_items(path: Path = STORE) -> list[dict]:
    return sorted(_load(path), key=_due)


def find(query: str, now: Optional[datetime] = None, path: Path = STORE) -> Optional[dict]:
    """By id, by words in the message, or ('', 'last', 'it', 'that') the one that just went off."""
    now = now or datetime.now()
    q = str(query or "").strip().lower()
    items = [i for i in all_items(path) if i.get("status") == "open"]
    if q in ("", "last", "it", "that", "this", "the last one"):
        fired = [i for i in items if now - timedelta(minutes=JUST_FIRED_MINUTES) <= _due(i) <= now + timedelta(minutes=1)]
        if fired:
            return fired[-1]
        past = [i for i in items if _due(i) <= now]
        return past[-1] if past else (items[0] if items else None)
    for i in items:
        if i["id"] == q:
            return i
    words = [w for w in re.findall(r"[a-z0-9]+", q) if w not in {"the", "my", "reminder", "a", "an", "to", "about"}]
    best, score = None, 0
    for i in items:
        hay = i["message"].lower()
        s = sum(1 for w in words if w in hay)
        if s > score:
            best, score = i, s
    return best


def today(now: Optional[datetime] = None, path: Path = STORE) -> list[dict]:
    now = now or datetime.now()
    return [i for i in all_items(path) if i.get("status") == "open" and _due(i).date() == now.date()]


# ── "10 minutes", "tomorrow", "at 5pm" → a time ────────────────────────────
_NUM_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10, "fifteen": 15,
              "twenty": 20, "thirty": 30, "forty five": 45, "half an": 0.5, "half a": 0.5, "couple of": 2,
              "a couple of": 2, "few": 3, "a few": 3}
_DIGIT_SPAN = re.compile(r"\b(\d+(?:\.\d+)?)\s*(minutes?|mins?|m|hours?|hrs?|h)\b")
_WORD_SPAN = re.compile(r"\b(" + "|".join(sorted((re.escape(k) for k in _NUM_WORDS), key=len, reverse=True))
                        + r")\s+(minutes?|mins?|hours?|hrs?)\b")


def parse_when(text: str, now: Optional[datetime] = None) -> Optional[datetime]:
    """When a snoozed reminder should come back. None if the words can't be read."""
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    t = str(text or "").strip().lower()
    if not t:
        return now + timedelta(minutes=10)
    m = _DIGIT_SPAN.search(t)
    n = float(m.group(1)) if m else None
    if not m:
        m = _WORD_SPAN.search(t)
        n = _NUM_WORDS.get(m.group(1)) if m else None
    if m and n:
        unit = m.group(2)
        return now + (timedelta(hours=n) if unit.startswith("h") else timedelta(minutes=n))
    day = now.date()
    if "tomorrow" in t:
        day = day + timedelta(days=1)
    clock = re.search(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", t)
    hour = minute = None
    if clock and (clock.group(3) or clock.group(2) or "at " in t):
        hour, minute = int(clock.group(1)), int(clock.group(2) or 0)
        if clock.group(3) == "pm" and hour < 12:
            hour += 12
        if clock.group(3) == "am" and hour == 12:
            hour = 0
    elif "morning" in t:
        hour, minute = 9, 0
    elif "noon" in t or "lunch" in t:
        hour, minute = 12, 30
    elif "afternoon" in t:
        hour, minute = 15, 0
    elif "evening" in t:
        hour, minute = 18, 0
    elif "tonight" in t or "night" in t:
        hour, minute = 20, 0
    elif "tomorrow" in t:
        hour, minute = 9, 0
    if hour is None or hour > 23 or minute > 59:
        return None
    when = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)
    if when <= now and "tomorrow" not in t:
        when += timedelta(days=1)
    return when


# ── actions ───────────────────────────────────────────────────────────────
def _friendly(dt: datetime, now: Optional[datetime] = None) -> str:
    now = now or datetime.now()
    clock = dt.strftime("%I:%M %p").lstrip("0")
    if dt.date() == now.date():
        return f"today at {clock}"
    if dt.date() == now.date() + timedelta(days=1):
        return f"tomorrow at {clock}"
    return dt.strftime("%A %d %B at ") + clock


def snooze(query: str, when_text: str, schedule: Callable[[datetime, str], str],
           now: Optional[datetime] = None, path: Path = STORE) -> str:
    """schedule(dt, message) registers the new reminder (actions.reminder) and returns its text."""
    now = now or datetime.now()
    item = find(query, now, path)
    if not item:
        return "There's no reminder to snooze."
    when = parse_when(when_text, now)
    if not when:
        return f"I couldn't tell when to bring back '{item['message']}'. Try '10 minutes' or 'tomorrow at 9'."
    result = schedule(when, item["message"])
    if not str(result).lower().startswith("reminder set"):
        return f"I couldn't snooze it: {result}"
    _update(item["id"], path, status="snoozed", snoozed_to=when.isoformat(timespec="minutes"))
    return f"Snoozed '{item['message']}' to {_friendly(when, now)}."


def prompt_block(now: Optional[datetime] = None, path: Path = STORE) -> str:
    now = now or datetime.now()
    items = today(now, path)
    if not items:
        return ""
    lines = ["=== TODAY'S REMINDERS ===",
             "If this is your first conversation with the user today, mention these once, briefly, "
             "right after your greeting."]
    for i in items:
        state = "done" if i.get("status") == "done" else ("passed" if _due(i) < now else "coming up")
        lines.append(f"- {_due(i).strftime('%H:%M')} {i['message']} ({state})")
    return "\n".join(lines)


def reminders_tool(parameters: dict | None = None, player=None, **_) -> str:
    params = parameters or {}
    action = str(params.get("action") or "list").strip().lower()
    query = str(params.get("which") or params.get("query") or "")
    now = datetime.now()
    if action in ("list", "today"):
        items = today(now) if action == "today" or params.get("scope") == "today" else \
            [i for i in all_items() if i.get("status") == "open" and _due(i) >= now - timedelta(hours=12)]
        if not items:
            return "No reminders " + ("today." if action == "today" else "coming up.")
        return "Reminders:\n" + "\n".join(f"- {_friendly(_due(i), now)}: {i['message']} (id {i['id']})" for i in items)
    if action == "snooze":
        from actions.reminder import reminder

        def schedule(dt: datetime, message: str) -> str:
            return reminder({"date": dt.strftime("%Y-%m-%d"), "time": dt.strftime("%H:%M"), "message": message},
                            player=player)
        return snooze(query, str(params.get("when") or ""), schedule, now)
    if action in ("done", "cancel"):
        item = find(query, now)
        if not item:
            return "I couldn't find that reminder."
        if action == "cancel" and item.get("task"):
            try:
                from actions.reminder import cancel_scheduled
                cancel_scheduled(item["task"])
            except Exception:
                pass
        _update(item["id"], status="done" if action == "done" else "cancelled")
        return ("Marked done: " if action == "done" else "Cancelled: ") + item["message"]
    return "Unknown reminders action. Use list, today, snooze, done or cancel."


TOOL = {
    "name": "reminders",
    "description": (
        "Reminders IRA has set. action=list (upcoming) or today; action=snooze when the user says "
        "'snooze it', 'remind me again in 10 minutes', 'move it to tomorrow' (which = 'last' for the one "
        "that just went off, when = '10 minutes' / 'tomorrow at 9' / 'tonight'); action=done or cancel "
        "(which = words from the reminder). To create a new reminder use the reminder tool."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "list | today | snooze | done | cancel"},
            "which": {"type": "STRING", "description": "'last' or words from the reminder, or its id"},
            "when": {"type": "STRING", "description": "snooze: '10 minutes', 'an hour', 'tomorrow', 'at 5pm'"},
        },
        "required": ["action"],
    },
    "handler": reminders_tool,
}
