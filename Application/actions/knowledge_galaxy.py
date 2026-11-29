"""Knowledge Galaxy by voice: the tool behind IRA's 3D notes galaxy.

"Ira, open knowledge galaxy" → your markdown notes as a 3D galaxy.
"Ira, ask my notes <question>" → answered from your notes, camera flies to the source.
"remember that <fact>" (galaxy open) → a new note in captures/, born live in the galaxy.
"Ira, butler mode on/off" → dry British butler for galaxy answers.
"use notes folder <path>", "rescan my notes", "close knowledge galaxy".

The notes folder is remembered in Application/Data/Knowledge Galaxy/settings.json.
Answers come from IRA's normal LLM fallback chain; no extra API key.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from core import galaxy_intents, knowledge_notes

# Set by IRA's main loop so typed questions and the mic button go through IRA's own
# voice pipeline (logged, spoken with IRA's TTS). Without a host, the tool answers
# directly (used by tests and when the window is driven on its own).
HOST: dict = {"submit": None, "listen": None, "speak": None}
_pushed_root: str | None = None
_lock = threading.Lock()


def _window(create: bool = True):
    from core.galaxy_window import GalaxyWindow
    window = GalaxyWindow.instance() if create else GalaxyWindow._instance
    if window is not None:
        window.on_submit = _on_submit
        window.on_listen = _on_listen
    return window


def _on_submit(text: str) -> None:
    """Typed in the galaxy's input bar."""
    galaxy_intents.set_focus(30)
    if HOST.get("submit"):
        HOST["submit"](text)
        return
    reply = knowledge_galaxy(galaxy_intents.match(text, galaxy_open=True, focused=galaxy_intents.take_focus()))
    if HOST.get("speak"):
        HOST["speak"](reply)


def _on_listen() -> None:
    """The galaxy's mic button: IRA's own microphone hears the next sentence."""
    galaxy_intents.set_focus(20)
    window = _window(create=False)
    if window:
        window.call("status", {"text": "listening…", "state": "listening"})
    if HOST.get("listen"):
        HOST["listen"]()


def prewarm(delay: float = 8.0) -> None:
    """Build the notes index on a low-priority background thread after startup,
    so the first "open knowledge galaxy" doesn't wait for a full scan."""
    def work():
        time.sleep(delay)
        try:
            knowledge_notes.shared_index()
        except Exception as exc:
            print(f"[Galaxy] prewarm skipped: {exc}")
    threading.Thread(target=work, daemon=True, name="Galaxy-prewarm").start()


def _push_graph(window, index: knowledge_notes.NotesIndex, force: bool = False) -> None:
    global _pushed_root
    key = f"{index.notes_dir}|{len(index.nodes)}|{id(index)}"
    if force or _pushed_root != key:
        window.call("load", {**index.graph(), "butler": knowledge_notes.butler_mode()}, wait=True, timeout=30)
        _pushed_root = key


def _resolve_folder(raw: str) -> Path | None:
    raw = (raw or "").strip().strip('"').rstrip(".")
    if not raw:
        return None
    path = Path(raw).expanduser()
    return path if path.is_dir() else None


def knowledge_galaxy(parameters: dict | None = None, player=None) -> str:
    p = dict(parameters or {})
    action = (p.get("action") or "open").strip().lower()
    try:
        with _lock:
            return _run(action, p)
    except Exception as exc:
        return f"The knowledge galaxy couldn't do that: {exc}"


def _run(action: str, p: dict) -> str:
    butler = knowledge_notes.butler_mode()
    if action == "butler":
        on = p.get("on")
        on = (str(on).lower() in ("1", "true", "on", "yes")) if on is not None else not butler
        knowledge_notes.save_settings(butler_mode=on)
        window = _window(create=False)
        if window and window.loaded.is_set():
            window.call("setButler", {"on": on})
        return ("Butler mode engaged, Yuvan. Do try to keep the questions interesting." if on
                else "Butler mode off. Back to plain old me.")

    if action == "close":
        window = _window(create=False)
        galaxy_intents.clear_focus()
        if window:
            window.close_galaxy()
        return "Closed the knowledge galaxy."

    if action == "folder" or (action == "open" and p.get("path")):
        folder = _resolve_folder(p.get("path", ""))
        if folder is None:
            return f"I can't find a folder at {p.get('path')}."
        knowledge_notes.save_settings(notes_dir=str(folder))
        window = _window()
        window.open()
        index = knowledge_notes.shared_index(folder)
        if not window.wait_ready():
            return "The knowledge galaxy page did not load."
        _push_graph(window, index, force=True)
        return knowledge_notes.greeting(len(index.nodes), butler)

    if action in ("open", "rescan"):
        # Show the window first so the page loads while the notes are indexed.
        window = _window()
        window.open()
        index = knowledge_notes.shared_index(rescan=(action == "rescan"))
        if not window.wait_ready():
            return "The knowledge galaxy page did not load."
        _push_graph(window, index, force=(action == "rescan"))
        if not index.nodes:
            return f"I found no markdown notes in {index.notes_dir}. Say 'use notes folder' and a path."
        return knowledge_notes.greeting(len(index.nodes), butler)

    if action == "ask":
        question = str(p.get("question") or "").strip()
        if not question:
            return "What would you like to ask your notes?"
        index = knowledge_notes.shared_index()
        window = _window()
        if not window.isVisible():
            window.open()
        ready = window.wait_ready()
        if ready:
            _push_graph(window, index)
            window.call("status", {"text": "thinking…", "state": "thinking", "you": question})
        result = index.ask(question, butler=butler)
        if ready:
            window.call("answer", result)
        return result["answer"]

    if action == "remember":
        text = str(p.get("text") or "").strip()
        index = knowledge_notes.shared_index()
        window = _window()
        if not window.isVisible():
            window.open()
        ready = window.wait_ready()
        if ready:
            _push_graph(window, index)
        made = index.remember(text)
        if ready:
            window.call("addNode", made)
        return knowledge_notes.remember_line(made["title"], butler)

    return f"I don't know the galaxy action '{action}'."


TOOL = {
    "name": "knowledge_galaxy",
    "description": (
        "IRA Knowledge Galaxy: the user's markdown notes as a 3D galaxy in a separate window, with answers "
        "drawn from those notes. Actions: open (optional path to a notes folder), close, ask (question: "
        "answer from the user's own notes and fly the camera to the source note), remember (text: save a "
        "new note to captures/), butler (on: true/false, dry British butler personality for galaxy answers), "
        "folder (path: change the notes folder), rescan. Use 'ask' when the user asks what their notes say."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "open | close | ask | remember | butler | folder | rescan"},
            "question": {"type": "STRING", "description": "Question for ask"},
            "text": {"type": "STRING", "description": "What to remember"},
            "path": {"type": "STRING", "description": "Notes folder for open or folder"},
            "on": {"type": "BOOLEAN", "description": "Butler mode on or off"},
        },
        "required": ["action"],
    },
    "handler": knowledge_galaxy,
}
