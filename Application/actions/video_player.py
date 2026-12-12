"""Play a video inside IRA's own player window and control it by voice.

Accepts a local file, a direct media link, a YouTube link, or a plain search
("play the Interstellar trailer"). YouTube links and searches are turned into
playable streams with yt-dlp; without it, IRA says so and the existing
youtube_video tool can still open the browser.

Videos start with the sound off unless asked otherwise: IRA's microphone is open
while a video plays, and a soundtrack would be heard as the user talking.
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path

_YOUTUBE = re.compile(r"(?:youtube\.com/|youtu\.be/)", re.IGNORECASE)
_MEDIA_EXT = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".wmv", ".flv", ".mpg", ".mpeg",
              ".mp3", ".m4a", ".wav", ".ogg", ".flac"}
_MAX_HEIGHT = 720          # the player window is small; lower resolution starts faster

# Bumped on every open/stop so a slow YouTube lookup cannot pop up a video after
# the user already said "stop".
_request_lock = threading.Lock()
_request_id = 0


def _new_request() -> int:
    global _request_id
    with _request_lock:
        _request_id += 1
        return _request_id


def _still_current(request: int) -> bool:
    with _request_lock:
        return request == _request_id


def _as_local_file(text: str) -> Path | None:
    candidate = Path(os.path.expandvars(os.path.expanduser(text.strip().strip('"\''))))
    try:
        return candidate if candidate.is_file() else None
    except OSError:
        return None


def _seconds(value) -> float | None:
    """'90', '1:30', '1m30s', '2 minutes' -> seconds. None when unreadable."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().lower()
    if re.fullmatch(r"-?\d+(?::\d{1,2}){1,2}", text):
        sign = -1 if text.startswith("-") else 1
        total = 0
        for part in text.lstrip("-").split(":"):
            total = total * 60 + int(part)
        return float(sign * total)
    units = {"h": 3600, "m": 60, "s": 1}
    found = re.findall(r"(-?\d+(?:\.\d+)?)\s*(h|hour|hours|m|min|mins|minute|minutes|s|sec|secs|second|seconds)?", text)
    if not found:
        return None
    return float(sum(float(n) * units[(u or "s")[0]] for n, u in found))


def resolve_youtube(link_or_search: str) -> dict:
    """{'video', 'sound', 'title'} or {'error'}; picks the original-language track."""
    try:
        import yt_dlp
    except ImportError:
        return {"error": "yt-dlp is not installed, so YouTube cannot play inside IRA. "
                         "Run: pip install yt-dlp"}
    query = link_or_search if _YOUTUBE.search(link_or_search) else f"ytsearch1:{link_or_search}"
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True,
                               "noplaylist": True}) as ydl:
            info = ydl.extract_info(query, download=False)
    except Exception as e:
        print(f"[Video] yt-dlp failed for {link_or_search!r}: {e}")
        return {"error": "YouTube would not give me that video. Check the connection or "
                         "update yt-dlp (pip install -U yt-dlp)."}
    if info and info.get("entries"):
        info = info["entries"][0]
    if not info:
        return {"error": "Nothing on YouTube matched that."}

    streams = [f for f in info.get("formats") or []
               if f.get("url") and str(f.get("protocol") or "").startswith("http")]

    def carries(fmt, kind):
        return fmt.get(kind) not in (None, "none")

    def pick(options):
        # Original-language audio first (YouTube marks dubs with a lower
        # language_preference), then bitrate.
        return max(options, key=lambda f: (f.get("language_preference") or 0, f.get("tbr") or 0),
                   default=None)

    title = info.get("title") or ""
    both = pick([f for f in streams if carries(f, "vcodec") and carries(f, "acodec")
                 and (f.get("height") or 0) <= _MAX_HEIGHT])
    if both:
        return {"video": both["url"], "sound": "", "title": title}

    picture_only = [f for f in streams if carries(f, "vcodec") and not carries(f, "acodec")]
    picture = (pick([f for f in picture_only if f.get("ext") == "mp4"
                     and (f.get("height") or 0) <= _MAX_HEIGHT]) or pick(picture_only))
    sound_only = [f for f in streams if carries(f, "acodec") and not carries(f, "vcodec")]
    sound = pick([f for f in sound_only if f.get("ext") == "m4a"]) or pick(sound_only)
    if not picture:
        return {"error": "That video has no stream IRA can play."}
    return {"video": picture["url"], "sound": (sound or {}).get("url", ""), "title": title}


def _window(create: bool = True):
    from core.video_window import VideoWindow
    if not create and not VideoWindow.is_open():
        return None
    window = VideoWindow.instance()
    if create:
        window.active = True
    return window


def _open(source: str, with_sound: bool, player) -> str:
    request = _new_request()
    local = _as_local_file(source)
    if local is not None:
        if local.suffix.lower() not in _MEDIA_EXT:
            return f"{local.name} doesn't look like a video or audio file."
        _window().open_sig.emit(str(local), "", local.stem, not with_sound)
        return f"Playing {local.name}" + ("." if with_sound else " with the sound off.")

    if re.match(r"https?://", source, re.IGNORECASE) and not _YOUTUBE.search(source):
        _window().open_sig.emit(source, "", source.rsplit("/", 1)[-1][:60], not with_sound)
        return "Playing that link" + ("." if with_sound else " with the sound off.")

    def resolve_and_play():
        found = resolve_youtube(source)
        if not _still_current(request):
            return
        if "error" in found:
            if player:
                player.write_log(f"[Video] {found['error']}")
            return
        _window().open_sig.emit(found["video"], found["sound"], found["title"], not with_sound)
        if player:
            player.write_log(f"[Video] Playing: {found['title']}")

    # Finding the stream takes a few seconds; answer straight away.
    threading.Thread(target=resolve_and_play, name="IRA-VideoResolve", daemon=True).start()
    return ("Finding it on YouTube now; it will open in the player"
            + (" in a moment." if with_sound else " with the sound off. Say 'sound on' to hear it."))


def video_player(parameters: dict = None, player=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "play").strip().lower().replace(" ", "_")
    source = str(params.get("source") or params.get("query") or "").strip()
    with_sound = str(params.get("sound", "")).strip().lower() in ("true", "1", "yes", "on")

    if action in ("play", "open", "watch"):
        if source:
            return _open(source, with_sound, player)
        action = "resume"

    if action in ("stop", "close"):
        _new_request()
        window = _window(create=False)
        if window is None:
            return "No video is playing."
        window.active = False
        window.close_sig.emit()
        return "Closed the video."

    window = _window(create=False)
    if window is None:
        return "No video is open. Tell me what to play."
    if action in ("pause",):
        window.pause_sig.emit(True)
        return "Paused."
    if action in ("resume", "continue", "unpause"):
        window.pause_sig.emit(False)
        return "Playing."
    if action in ("sound_on", "unmute"):
        window.mute_sig.emit(False)
        return "Sound on."
    if action in ("sound_off", "mute"):
        window.mute_sig.emit(True)
        return "Sound off."
    if action in ("forward", "back", "rewind", "seek", "jump_to"):
        amount = _seconds(params.get("seconds", params.get("value")))
        if amount is None:
            return "How far should I move it? For example 30 seconds or 1:20."
        if action in ("back", "rewind"):
            window.seek_sig.emit(int(-abs(amount) * 1000), True)
            return f"Back {int(abs(amount))} seconds."
        if action == "forward":
            window.seek_sig.emit(int(abs(amount) * 1000), True)
            return f"Forward {int(abs(amount))} seconds."
        window.seek_sig.emit(int(max(0, amount) * 1000), False)
        return "Jumped there."
    if action == "status":
        state = window.state
        if not state.get("title") and not state.get("duration_ms"):
            return "The player is open but nothing is loaded."
        from core.video_window import _clock
        return (f"{state.get('title') or 'The video'} is {'playing' if state.get('playing') else 'paused'} "
                f"at {_clock(state.get('position_ms', 0))} of {_clock(state.get('duration_ms', 0))}"
                + (", sound off." if state.get("muted", True) else "."))
    return ("I can play, pause, resume, sound_on, sound_off, forward, back, jump_to, "
            "status or stop a video.")


TOOL = {
    "name": "video_player",
    "description": (
        "Plays a video inside IRA's own player window and controls it: a local video file, "
        "a direct media link, a YouTube link, or a YouTube search like 'the new Dune trailer'. "
        "Use when the user wants to WATCH something here or play a video file. Also pauses, "
        "resumes, turns the video's sound on/off, skips forward/back, jumps to a time, reports "
        "the position, and closes it. Videos start with sound off unless the user asks for sound. "
        "For opening YouTube in the web browser, use youtube_video instead."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action":  {"type": "STRING", "description": (
                "play (default) | pause | resume | sound_on | sound_off | forward | back | "
                "jump_to | status | stop")},
            "source":  {"type": "STRING", "description": "For play: file path, URL, or what to search on YouTube"},
            "sound":   {"type": "STRING", "description": "For play: 'true' to start with sound"},
            "seconds": {"type": "STRING", "description": "For forward/back: how far (e.g. 30, '2 minutes'); for jump_to: the time (e.g. '1:20')"},
        },
        "required": [],
    },
    "handler": video_player,
}
