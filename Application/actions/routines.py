"""Voice-accessible scheduler for recurring and proactive IRA routines."""
from __future__ import annotations

from datetime import datetime


def _trigger(args):
    from core.routines import rules

    on = str(args.get("on") or "").strip().lower()
    if on == "startup":
        return {"type": "startup"}
    if on == "idle":
        return {"type": "idle", "minutes": int(args.get("idle_minutes") or 15),
                "cooldown": int(args.get("cooldown_minutes") or 20)}
    if any(args.get(key) for key in ("at", "time", "monthly_day", "every_minutes")):
        return {"type": "time", "rule": rules.rule_from_args(args, datetime.now().astimezone().tzinfo)}
    return None


def _row(engine, routine):
    next_run = ""
    if routine["trigger"]["type"] == "time" and routine.get("next_ts"):
        next_run = " · next " + datetime.fromtimestamp(routine["next_ts"]).strftime("%Y-%m-%d %H:%M")
    kind = routine.get("builtin") if routine["kind"] == "builtin" else routine["kind"]
    return (f"{routine['id']} [{'on' if routine['enabled'] else 'off'}] {routine['name']} "
            f"({kind}) · {engine.describe(routine)}{next_run}")


def routines(parameters=None, player=None, **_kwargs):
    from core.routines.ira_adapter import engine as get_engine

    engine = get_engine()
    if engine is None:
        return "Routines are not active yet. Restart IRA and try again."
    args = dict(parameters or {})
    action = str(args.get("action") or "list").strip().lower()
    try:
        if action == "list":
            rows = [_row(engine, item) for item in engine.list()]
            rows.append(f"Quiet hours: {engine.quiet_hours() or 'off'}")
            result = "\n".join(rows)
            if player:
                player.show_content("ROUTINES", result)
            return result

        if action == "quiet_hours":
            value = engine.set_quiet_hours(args.get("between") or "")
            return f"Quiet hours set to {value or 'off'}."

        if action == "add":
            kind = str(args.get("kind") or "").strip().lower()
            if kind not in {"say", "prompt", "task"}:
                return "Choose routine kind say, prompt, or task."
            trigger = _trigger(args)
            if trigger is None:
                return "Set when using at, time, monthly_day, every_minutes, or on startup/idle."
            item = engine.add(
                name=args.get("name") or args.get("text") or "",
                kind=kind,
                text=args.get("text") or "",
                trigger=trigger,
                deliver=args.get("deliver") or "voice",
                agent=args.get("agent") or "general",
                minutes=args.get("minutes") or 10,
                quiet=args.get("quiet"),
            )
            return f"Routine created: {item['name']} ({item['id']}) — {engine.describe(item)}."

        routine_id = str(args.get("id") or "").strip()
        if not routine_id and args.get("builtin"):
            found = engine.find_builtin(str(args["builtin"]).strip().lower())
            routine_id = found["id"] if found else ""
        if not routine_id:
            return "Tell me the routine ID from the list, or name a built-in routine."

        if action == "remove":
            return ("Routine removed." if engine.remove(routine_id) else "I couldn't find that routine.")
        if action == "run_now":
            return f"Routine ran: {engine.run_now(routine_id)}."
        if action == "update":
            fields = {key: args[key] for key in ("name", "text", "deliver", "agent", "minutes", "quiet", "enabled")
                      if key in args and args[key] is not None}
            trigger = _trigger(args)
            if trigger:
                fields["trigger"] = trigger
            if args.get("news_topic") is not None or args.get("news") is not None or args.get("extra") is not None:
                fields["options"] = {key: args[key] for key in ("news_topic", "news", "extra") if key in args}
            if args.get("focuses"):
                fields.setdefault("options", {})["focuses"] = [
                    str(value).strip() for value in args["focuses"] if str(value).strip()
                ]
            if not fields:
                return "Tell me what to change."
            item = engine.update(routine_id, **fields)
            if item.get("builtin") == "briefing" and "enabled" in fields:
                from core.config_manager import save_brief_enabled
                save_brief_enabled(bool(item["enabled"]))
            return f"Routine updated: {item['name']} — {engine.describe(item)}."
        return "Choose add, list, update, remove, run_now, or quiet_hours."
    except (ValueError, TypeError) as exc:
        return f"I couldn't update the routine: {exc}"


TOOL = {
    "name": "routines",
    "description": (
        "Manage persistent routines. Use add to schedule a spoken reminder (say), an instruction "
        "that IRA handles at the scheduled time (prompt), or a background job (task). Triggers: at "
        "a date/time, recurring time plus days, monthly_day, every_minutes, startup, or idle. "
        "Use quiet_hours with HH:MM-HH:MM to silence unprompted routines. Built-ins: briefing, "
        "checkin, news_watch. Actions: add, list, update, remove, run_now, quiet_hours."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["add", "list", "update", "remove", "run_now", "quiet_hours"]},
            "id": {"type": "STRING"}, "builtin": {"type": "STRING"},
            "name": {"type": "STRING"}, "kind": {"type": "STRING", "enum": ["say", "prompt", "task"]},
            "text": {"type": "STRING"}, "at": {"type": "STRING"}, "time": {"type": "STRING"},
            "days": {"type": "ARRAY", "items": {"type": "INTEGER"}}, "monthly_day": {"type": "INTEGER"},
            "every_minutes": {"type": "INTEGER"}, "between": {"type": "STRING"},
            "on": {"type": "STRING", "enum": ["startup", "idle"]}, "idle_minutes": {"type": "INTEGER"},
            "cooldown_minutes": {"type": "INTEGER"}, "enabled": {"type": "BOOLEAN"},
            "quiet": {"type": "BOOLEAN"}, "deliver": {"type": "STRING", "enum": ["voice", "panel", "silent"]},
            "agent": {"type": "STRING"}, "minutes": {"type": "INTEGER"},
            "news_topic": {"type": "STRING"}, "news": {"type": "BOOLEAN"}, "extra": {"type": "STRING"},
            "focuses": {"type": "ARRAY", "items": {"type": "STRING"}},
        },
        "required": ["action"],
    },
    "handler": routines,
}
