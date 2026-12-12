"""
core/pronunciation.py — words IRA has been taught to say differently.

Text-to-speech engines guess at names, brands and acronyms, and they often guess
wrong: a city spoken letter by letter, a friend's name read the English way.
The user can teach IRA once ("say Kedasu as keh-DAH-soo") and every voice
engine hears the respelling from then on. The text shown on screen is never
changed; only what is spoken.

Entries live in core/memory/pronunciations.json as {"word": "how to say it"}.
Matches are whole words or phrases, case-insensitive, longest first, so
"New Delhi" wins over "Delhi".
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

STORE = Path(__file__).resolve().parent / "memory" / "pronunciations.json"
_MAX_LEN = 80

_lock = threading.Lock()
_cache: tuple[float, dict[str, str], re.Pattern | None] | None = None


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:_MAX_LEN]


def load() -> dict[str, str]:
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    return {_clean(k): _clean(v) for k, v in data.items() if _clean(k) and _clean(v)}


def _save(entries: dict[str, str]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(dict(sorted(entries.items(), key=lambda kv: kv[0].casefold())),
                              indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, STORE)


def _compiled() -> tuple[dict[str, str], re.Pattern | None]:
    """Entries and their matcher, rebuilt only when the file changes."""
    global _cache
    try:
        stamp = STORE.stat().st_mtime
    except OSError:
        stamp = -1.0
    with _lock:
        if _cache is None or _cache[0] != stamp:
            entries = load()
            folded = {k.casefold(): v for k, v in entries.items()}
            pattern = None
            if folded:
                alternatives = "|".join(re.escape(k) for k in sorted(entries, key=len, reverse=True))
                pattern = re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)", re.IGNORECASE)
            _cache = (stamp, folded, pattern)
        return _cache[1], _cache[2]


def apply(text: str) -> str:
    """Swap taught words for their spoken form. Never raises."""
    try:
        folded, pattern = _compiled()
        if pattern is None or not text:
            return text
        return pattern.sub(lambda m: folded.get(m.group().casefold(), m.group()), text)
    except Exception:
        return text


def teach(word: str, spoken_as: str) -> str:
    word, spoken_as = _clean(word), _clean(spoken_as)
    if not word or not spoken_as:
        return "Tell me the word and how it should sound."
    with _lock:
        entries = load()
        for existing in [k for k in entries if k.casefold() == word.casefold()]:
            del entries[existing]
        entries[word] = spoken_as
        _save(entries)
    return f"Got it. I'll say {word} as {spoken_as}."


def forget(word: str) -> str:
    word = _clean(word)
    with _lock:
        entries = load()
        matches = [k for k in entries if k.casefold() == word.casefold()]
        if not matches:
            return f"I don't have a pronunciation saved for {word}."
        for k in matches:
            del entries[k]
        _save(entries)
    return f"Forgotten. I'll say {word} the default way again."


def describe() -> str:
    entries = load()
    if not entries:
        return "I haven't been taught any pronunciations yet."
    pairs = [f"{k} as {v}" for k, v in entries.items()]
    return f"I say {len(pairs)} word{'s' if len(pairs) != 1 else ''} my own way: " + "; ".join(pairs[:20]) + "."
