"""Teach IRA how to say a name or word out loud."""
from __future__ import annotations

from core import pronunciation


def pronunciation_tool(parameters: dict = None, player=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "teach").strip().lower()
    word = params.get("word", "")
    if action in ("list", "show"):
        return pronunciation.describe()
    if action in ("forget", "remove", "reset"):
        result = pronunciation.forget(word)
    else:
        result = pronunciation.teach(word, params.get("spoken_as", ""))
    if player:
        player.write_log(f"[Voice] {result}")
    return result


TOOL = {
    "name": "pronunciation",
    "description": (
        "Teach IRA how to pronounce a word, name, brand or acronym when the user says "
        "she is saying it wrong, e.g. 'say Kedasu as keh-DAH-soo' or 'pronounce SQL as sequel'. "
        "Also lists or forgets taught pronunciations. Only changes how IRA speaks, not what she writes."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action":    {"type": "STRING", "description": "teach (default) | forget | list"},
            "word":      {"type": "STRING", "description": "The word or phrase as written"},
            "spoken_as": {"type": "STRING",
                          "description": "How it should sound, spelled out phonetically "
                                         "(e.g. 'keh-DAH-soo'). Needed for teach."},
        },
        "required": [],
    },
    "handler": pronunciation_tool,
}
