"""Bring a running app to the front, close it politely, or list what matches a name.

Adapted from Mark-LVII's application identity module (CC BY-NC 4.0, see
MARK-LVII-ATTRIBUTION.md). A spoken name ("spotify", "vs code") is matched against
what is actually running. Closing asks the app to close the way its X button does,
so unsaved work gets a chance to prompt, and IRA's own processes are never a target.
"""
from __future__ import annotations


def app_control(parameters: dict | None = None, player=None) -> str:
    from core import appidentity

    p = parameters or {}
    action = (p.get("action") or "focus").strip().lower()
    name = (p.get("app") or p.get("name") or "").strip()
    if not name:
        return "Which app? Say its name."

    matches = appidentity.running(name)
    if not matches:
        if appidentity.running(name, include_self=True):
            return f"'{name}' is IRA itself, so I left it alone."
        return f"{name} is not running."

    if action == "list":
        labels = sorted({m.label for m in matches})
        return f"Running apps matching {name}: " + ", ".join(labels)

    if action == "focus":
        for match in matches:
            if appidentity.focus(match):
                return f"Brought {match.label} to the front."
        return f"{matches[0].label} is running but Windows would not bring it to the front."

    if action == "close":
        target = matches[0]
        same_app = [m for m in matches if m.name.lower() == target.name.lower()]
        closed, details = 0, []
        for match in same_app[:10]:
            gone, detail = appidentity.request_close(match)
            closed += gone
            if not gone and detail:
                details.append(detail)
        if closed == len(same_app):
            return f"Closed {target.label}."
        if closed:
            return f"Closed {closed} of {len(same_app)} {target.label} windows. " + (details[0] if details else "")
        return f"{target.label} did not close. " + (details[0] if details else "It may be asking to save your work.")

    return "Choose one of: focus, close, list."


TOOL = {
    "name": "app_control",
    "description": (
        "Work with apps that are already running: focus (bring to the front instead of "
        "opening a second copy), close (politely, like pressing X, so unsaved work can "
        "prompt), or list what matches a name."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "focus | close | list"},
            "app": {"type": "STRING", "description": "App name as the user said it, e.g. spotify, vs code"},
        },
        "required": ["action", "app"],
    },
    "handler": app_control,
}
