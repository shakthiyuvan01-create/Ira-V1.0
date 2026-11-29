"""Learned rules: standing instructions the user teaches IRA.

Adapted from the owner's Brahma Sol learned-rules engine. Rules such as
"from now on, answer in short sentences" are stored in core/config (ignored by
Git) and added to every system prompt, so IRA's behaviour changes without
editing code. Only explicit phrasings are learned automatically; corrections
inside ordinary requests are left to the conversation.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

RULES_FILE = Path(__file__).resolve().parent / "config" / "learned_rules.json"
_LOCK = threading.Lock()
_MAX_RULES_IN_PROMPT = 25


def _load() -> list[dict]:
    try:
        data = json.loads(RULES_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def _save(rules: list[dict]) -> None:
    RULES_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = RULES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(rules, indent=2), encoding="utf-8")
    tmp.replace(RULES_FILE)


def add_rule(text: str, origin: str = "user") -> dict[str, Any]:
    text = " ".join((text or "").split())
    if len(text) < 4:
        return {"ok": False, "message": "That rule is too short to keep."}
    text = text[0].upper() + text[1:]
    with _LOCK:
        rules = _load()
        for rule in rules:
            if rule.get("rule", "").lower() == text.lower():
                rule["active"] = True
                _save(rules)
                return {"ok": True, "rule": rule, "message": f"I already follow this: {text}"}
        rule = {"id": uuid.uuid4().hex[:6], "rule": text, "origin": origin,
                "active": True, "created_at": time.time()}
        rules.append(rule)
        _save(rules)
    return {"ok": True, "rule": rule, "message": f"Got it. From now on: {text}"}


def list_rules(active_only: bool = False) -> list[dict]:
    rules = _load()
    return [r for r in rules if r.get("active", True)] if active_only else rules


def set_active(rule_id: str, active: bool) -> dict[str, Any]:
    with _LOCK:
        rules = _load()
        for rule in rules:
            if rule.get("id") == rule_id:
                rule["active"] = active
                _save(rules)
                return {"ok": True, "message": f"Rule {rule_id} {'on' if active else 'off'}."}
    return {"ok": False, "message": f"No rule with id {rule_id}."}


def delete_rule(rule_id: str) -> dict[str, Any]:
    with _LOCK:
        rules = _load()
        kept = [r for r in rules if r.get("id") != rule_id]
        if len(kept) == len(rules):
            return {"ok": False, "message": f"No rule with id {rule_id}."}
        _save(kept)
    return {"ok": True, "message": f"Removed rule {rule_id}."}


def prompt_section() -> str:
    """Active rules formatted for the system prompt ("" when there are none)."""
    active = [r["rule"] for r in list_rules(active_only=True) if r.get("rule")]
    if not active:
        return ""
    lines = "\n".join(f"- {rule}" for rule in active[-_MAX_RULES_IN_PROMPT:])
    return "\nStanding instructions the user taught you (follow them):\n" + lines + "\n"


_EXPLICIT = re.compile(
    r"^\s*(?:from now on|going forward|in future|always|never)\b[\s,:]*(.+)$",
    re.IGNORECASE,
)


def learn_from_utterance(text: str) -> dict | None:
    """Store a rule when the user states one explicitly ("from now on, ...")."""
    raw = (text or "").strip().rstrip(".!")
    m = _EXPLICIT.match(raw)
    if not m or len(raw.split()) < 4 or "?" in raw:
        return None
    if re.match(r"^\s*never\s*mind\b", raw, re.IGNORECASE):
        return None
    low = raw.lower()
    rule = raw if low.startswith(("always", "never")) else m.group(1).strip()
    result = add_rule(rule, origin="conversation")
    return result.get("rule") if result.get("ok") else None


def learned_rules(parameters: dict | None = None) -> str:
    p = parameters or {}
    action = (p.get("action") or "list").strip().lower()
    if action == "add":
        return add_rule(p.get("rule", ""))["message"]
    if action in ("delete", "remove"):
        return delete_rule(p.get("id", ""))["message"]
    if action in ("enable", "disable"):
        return set_active(p.get("id", ""), action == "enable")["message"]
    rules = list_rules()
    if not rules:
        return "You haven't taught me any standing rules yet."
    return "Your rules:\n" + "\n".join(
        f"{r['id']}: {r['rule']}{'' if r.get('active', True) else ' (off)'}" for r in rules
    )


TOOL = {
    "name": "learned_rules",
    "description": (
        "Manage standing instructions the user wants IRA to always follow "
        "(for example 'always reply in English', 'never open Edge'). "
        "Use add when the user states a lasting preference; list, delete, enable or disable otherwise."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "add | list | delete | enable | disable"},
            "rule": {"type": "STRING", "description": "The rule text, for add"},
            "id": {"type": "STRING", "description": "Rule id, for delete, enable or disable"},
        },
        "required": ["action"],
    },
    "handler": learned_rules,
}


class LearnedRulesEngine:
    """Compatibility wrapper for code written against the older class-based API
    (the auto-heal engine uses it). Same storage as the functions above."""

    add_rule = staticmethod(lambda rule_text, category="general", origin="user": add_rule(rule_text, origin))
    list_rules = staticmethod(list_rules)
    delete_rule = staticmethod(delete_rule)
    get_prompt_injections = staticmethod(prompt_section)

    @staticmethod
    def toggle_rule(rule_id: str) -> dict:
        rule = next((r for r in list_rules() if r.get("id") == rule_id), None)
        if rule is None:
            return {"ok": False, "message": f"No rule with id {rule_id}."}
        return set_active(rule_id, not rule.get("active", True))
