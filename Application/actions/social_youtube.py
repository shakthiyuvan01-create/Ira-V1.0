"""
actions/social_youtube.py — IRA ↔ the user's own YouTube channel.

Uses the YouTube Data API v3 with OAuth 2.0 (an installed "Desktop app" client),
so IRA acts as the signed-in channel owner, not as an anonymous viewer.

What it can do
    connect   sign in once in the browser; the token is kept locally
    stats     subscribers, total views, video count
    videos    the latest uploads with their view counts
    comments  the latest comments across the channel (numbered, so the user
              can say "reply to comment 2")
    reply     reply to one of those comments                       (WRITE)
    upload    upload a video file                                  (WRITE)

Writes are never run from here directly by voice: main.py parks them behind
core/confirm.py and only calls `run_write()` after the user presses CONFIRM.

Files (all under core/config/, all git-ignored):
    youtube_client_secret.json   the OAuth client downloaded from Google Cloud
    youtube_token.json           the user's refresh token, written on connect

Note on uploads: Google locks videos uploaded through an *unaudited* API
project to Private. IRA therefore uploads as Private by default and says so;
the user can flip it to Public in YouTube Studio, or apply for the free API
audit to lift the restriction.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import Any


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


CONFIG_DIR = _base_dir() / "core" / "config"
CLIENT_SECRET_PATH = CONFIG_DIR / "youtube_client_secret.json"
TOKEN_PATH = CONFIG_DIR / "youtube_token.json"

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",   # read + comment
]

VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv", ".flv")
PRIVACY = ("private", "unlisted", "public")

# The last comments read out loud, so "reply to comment 2" knows which one.
_last_comments: list[dict] = []
_connect_lock = threading.Lock()


class NotConnected(RuntimeError):
    """Raised when there is no client secret or no saved sign-in yet."""


# ── Setup / credentials ─────────────────────────────────────────────────────

def save_client_secret(value: str) -> str:
    """Store the OAuth client. `value` is a path to the downloaded JSON or the
    JSON text itself. Returns a short status sentence."""
    value = (value or "").strip().strip('"')
    if not value:
        return ""
    if value.startswith("{"):
        text = value
    else:
        p = Path(os.path.expanduser(value))
        if not p.is_file():
            raise ValueError(f"YouTube client file not found: {p}")
        text = p.read_text(encoding="utf-8")
    data = json.loads(text)
    kind = "installed" if "installed" in data else "web" if "web" in data else ""
    if not kind or not data[kind].get("client_id"):
        raise ValueError("That is not a Google OAuth client JSON (no client_id).")
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CLIENT_SECRET_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    if kind == "web":
        return "YouTube client saved, but it is a Web client. Create a Desktop app client instead."
    return "YouTube client saved."


def has_client_secret() -> bool:
    return CLIENT_SECRET_PATH.is_file()


def is_connected() -> bool:
    return TOKEN_PATH.is_file()


def status() -> str:
    if not has_client_secret():
        return "Not set up: add the OAuth client JSON."
    if not is_connected():
        return "Client saved. Press CONNECT YOUTUBE to sign in."
    return "Connected."


def disconnect() -> None:
    try:
        TOKEN_PATH.unlink()
    except FileNotFoundError:
        pass


def connect() -> str:
    """Run the one-time browser sign-in and save the refresh token."""
    if not has_client_secret():
        raise NotConnected("Add your YouTube OAuth client JSON in Settings → Social first.")
    from google_auth_oauthlib.flow import InstalledAppFlow

    with _connect_lock:
        flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET_PATH), SCOPES)
        creds = flow.run_local_server(
            port=0, open_browser=True, prompt="consent",
            authorization_prompt_message="",
            success_message="IRA is connected to YouTube. You can close this tab.",
        )
        TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    try:
        ch = _my_channel(_service())
        return f"Connected to YouTube as {ch['snippet']['title']}."
    except Exception:
        return "Connected to YouTube."


def _credentials():
    if not has_client_secret():
        raise NotConnected("YouTube isn't set up yet. Add the OAuth client JSON in Settings → Social.")
    if not is_connected():
        raise NotConnected("YouTube isn't signed in yet. Press CONNECT YOUTUBE in Settings → Social.")
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:
                raise NotConnected(
                    "Your YouTube sign-in has expired. Press CONNECT YOUTUBE in "
                    f"Settings → Social to sign in again. ({e})"
                ) from e
            TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise NotConnected("YouTube sign-in is incomplete. Press CONNECT YOUTUBE again.")
    return creds


def _service():
    from googleapiclient.discovery import build
    return build("youtube", "v3", credentials=_credentials(), cache_discovery=False)


def _my_channel(yt) -> dict:
    resp = yt.channels().list(part="snippet,statistics,contentDetails", mine=True).execute()
    items = resp.get("items") or []
    if not items:
        raise RuntimeError("This Google account has no YouTube channel.")
    return items[0]


# ── Read actions ────────────────────────────────────────────────────────────

def _n(value: Any) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "hidden"


def channel_stats() -> str:
    ch = _my_channel(_service())
    s = ch.get("statistics", {})
    subs = "hidden" if s.get("hiddenSubscriberCount") else _n(s.get("subscriberCount"))
    return (f"{ch['snippet']['title']} has {subs} subscribers, "
            f"{_n(s.get('viewCount'))} total views and {_n(s.get('videoCount'))} videos.")


def latest_videos(count: int = 5) -> str:
    yt = _service()
    ch = _my_channel(yt)
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(
        part="contentDetails", playlistId=uploads, maxResults=max(1, min(count, 25))
    ).execute().get("items", [])
    ids = [i["contentDetails"]["videoId"] for i in items]
    if not ids:
        return "Your channel has no uploads yet."
    videos = yt.videos().list(part="snippet,statistics,status", id=",".join(ids)).execute().get("items", [])
    lines = []
    for i, v in enumerate(videos, 1):
        st = v.get("statistics", {})
        priv = v.get("status", {}).get("privacyStatus", "")
        tag = f" ({priv})" if priv and priv != "public" else ""
        lines.append(f"{i}. {v['snippet']['title']}{tag}: {_n(st.get('viewCount'))} views, "
                     f"{_n(st.get('likeCount'))} likes, {_n(st.get('commentCount'))} comments")
    return "Your latest videos:\n" + "\n".join(lines)


def latest_comments(count: int = 5) -> str:
    global _last_comments
    yt = _service()
    ch = _my_channel(yt)
    threads = yt.commentThreads().list(
        part="snippet", allThreadsRelatedToChannelId=ch["id"],
        maxResults=max(1, min(count, 20)), order="time", textFormat="plainText",
    ).execute().get("items", [])
    if not threads:
        _last_comments = []
        return "There are no comments on your videos yet."

    ids = list({t["snippet"].get("videoId") for t in threads if t["snippet"].get("videoId")})
    titles = {}
    if ids:
        for v in yt.videos().list(part="snippet", id=",".join(ids[:50])).execute().get("items", []):
            titles[v["id"]] = v["snippet"]["title"]

    _last_comments = []
    lines = []
    for i, t in enumerate(threads, 1):
        top = t["snippet"]["topLevelComment"]
        sn = top["snippet"]
        video = titles.get(t["snippet"].get("videoId"), "a video")
        _last_comments.append({"id": top["id"], "author": sn.get("authorDisplayName", ""),
                               "text": sn.get("textDisplay", ""), "video": video})
        lines.append(f"{i}. {sn.get('authorDisplayName', 'Someone')} on \"{video}\": "
                     f"{sn.get('textDisplay', '').strip()[:300]}")
    return ("Latest comments (say \"reply to comment 2 with ...\" to answer one):\n"
            + "\n".join(lines))


# ── Write actions (run only after the on-screen CONFIRM) ────────────────────

def resolve_comment(ref: Any) -> dict:
    """Turn "2", 2 or a raw comment id into a remembered comment."""
    ref = str(ref or "").strip().lstrip("#")
    if ref.isdigit() and 1 <= int(ref) <= len(_last_comments):
        return _last_comments[int(ref) - 1]
    for c in _last_comments:
        if c["id"] == ref:
            return c
    if ref and not ref.isdigit():
        return {"id": ref, "author": "", "text": "", "video": ""}
    raise ValueError("Which comment? Ask me to read your YouTube comments first, "
                     "then say the comment number.")


def reply_to_comment(comment_id: str, text: str) -> str:
    _service().comments().insert(
        part="snippet", body={"snippet": {"parentId": comment_id, "textOriginal": text}}
    ).execute()
    return "Reply posted on YouTube."


def find_video(path: str = "") -> Path:
    """The file to upload: the given path, or the newest video in Videos,
    Desktop or Downloads when the user just says "this video"."""
    path = (path or "").strip().strip('"')
    if path:
        p = Path(os.path.expanduser(path))
        if p.is_file():
            return p
        raise FileNotFoundError(f"I couldn't find the video file {p}.")
    home = Path.home()
    newest, newest_t = None, 0.0
    for folder in (home / "Videos", home / "Desktop", home / "Downloads"):
        if not folder.is_dir():
            continue
        try:
            for f in folder.iterdir():
                if f.suffix.lower() in VIDEO_EXTS and f.is_file():
                    t = f.stat().st_mtime
                    if t > newest_t:
                        newest, newest_t = f, t
        except OSError:
            continue
    if newest is None:
        raise FileNotFoundError("Which video? I found none in Videos, Desktop or Downloads. "
                                "Say or paste the file's full path.")
    return newest


def upload_video(path: str, title: str = "", description: str = "",
                 privacy: str = "private", tags: list[str] | None = None,
                 progress=None) -> str:
    from googleapiclient.http import MediaFileUpload

    p = find_video(path)
    privacy = privacy if privacy in PRIVACY else "private"
    body = {
        "snippet": {"title": (title or p.stem)[:100], "description": description[:5000],
                    "tags": tags or [], "categoryId": "22"},
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(str(p), chunksize=8 * 1024 * 1024, resumable=True)
    req = _service().videos().insert(part="snippet,status", body=body, media_body=media)
    resp, last = None, -1
    while resp is None:
        st, resp = req.next_chunk()
        if st and progress:
            pct = int(st.progress() * 100)
            if pct // 25 != last // 25:
                progress(f"YouTube upload {pct}%")
            last = pct
    vid = resp.get("id", "")
    url = f"https://youtu.be/{vid}" if vid else ""
    note = (" It is Private for now; change it in YouTube Studio when you're ready."
            if privacy == "private" else "")
    return f"Uploaded \"{body['snippet']['title']}\" to YouTube: {url}.{note}"


# ── Tool entry points (called from main.py) ─────────────────────────────────

WRITE_ACTIONS = ("upload", "reply")


def is_write(args: dict) -> bool:
    return str(args.get("action") or "").lower() in WRITE_ACTIONS


def describe_write(args: dict) -> tuple[str, str]:
    """(title, detail) for the confirmation banner. Raises with a spoken
    sentence when the request is incomplete, so nothing half-formed is shown."""
    action = str(args.get("action") or "").lower()
    if action == "upload":
        p = find_video(str(args.get("path") or ""))
        privacy = str(args.get("privacy") or "private").lower()
        size = p.stat().st_size / (1024 * 1024)
        title = str(args.get("title") or p.stem)
        return ("Upload this video to YouTube?",
                f"File: {p}\nSize: {size:,.1f} MB\nTitle: {title}\nVisibility: {privacy}\n"
                + (f"\nDescription:\n{args.get('description')}" if args.get("description") else ""))
    if action == "reply":
        text = str(args.get("text") or "").strip()
        if not text:
            raise ValueError("What should the reply say?")
        c = resolve_comment(args.get("comment"))
        quoted = f"{c['author']}: \"{c['text'][:200]}\"\n\n" if c.get("text") else ""
        return ("Reply to this YouTube comment?", f"{quoted}Your reply:\n{text}")
    raise ValueError(f"Unknown YouTube write action: {action}")


def run_write(args: dict, progress=None) -> str:
    action = str(args.get("action") or "").lower()
    try:
        if action == "upload":
            tags = [t.strip() for t in str(args.get("tags") or "").split(",") if t.strip()]
            return upload_video(str(args.get("path") or ""), str(args.get("title") or ""),
                                str(args.get("description") or ""),
                                str(args.get("privacy") or "private").lower(), tags, progress)
        if action == "reply":
            c = resolve_comment(args.get("comment"))
            return reply_to_comment(c["id"], str(args.get("text") or "").strip())
    except NotConnected as e:
        return str(e)
    except Exception as e:
        return f"YouTube {action} failed: {_explain(e)}"
    return f"Unknown YouTube action: {action}"


def youtube_account(parameters=None, response=None, player=None, **_) -> str:
    """Read-only actions plus connect. Writes go through describe_write/run_write."""
    args = dict(parameters or {})
    action = str(args.get("action") or "stats").lower()
    try:
        count = int(args.get("count") or 5)
    except (TypeError, ValueError):
        count = 5
    try:
        if action == "connect":
            return connect()
        if action in ("stats", "channel"):
            return channel_stats()
        if action in ("videos", "latest_videos"):
            return latest_videos(count)
        if action in ("comments", "read_comments"):
            return latest_comments(count)
        if action in WRITE_ACTIONS:
            return "That needs your confirmation on screen first."
        return f"I can't do '{action}' on YouTube yet. Try stats, videos, comments, reply or upload."
    except NotConnected as e:
        return str(e)
    except Exception as e:
        return f"YouTube {action} failed: {_explain(e)}"


def _explain(e: Exception) -> str:
    """Make a googleapiclient HttpError readable out loud."""
    try:
        from googleapiclient.errors import HttpError
        if isinstance(e, HttpError):
            data = json.loads(e.content.decode("utf-8", "replace"))
            err = data.get("error", {})
            reason = (err.get("errors") or [{}])[0].get("reason", "")
            if reason == "quotaExceeded":
                return "the daily YouTube API quota is used up. It resets at midnight Pacific time."
            if reason in ("youtubeSignupRequired", "channelNotFound"):
                return "this Google account has no YouTube channel."
            return err.get("message") or str(e)
    except Exception:
        pass
    return str(e)
