"""
actions/social_instagram.py — IRA ↔ the user's own Instagram account.

Works only with an Instagram **Business or Creator** account. Personal
accounts cannot use Meta's API at all; switching is free and takes a minute
in the Instagram app (Settings → Account type and tools → Switch to
professional account).

Two kinds of access token are accepted, detected automatically:

  * "IGAA…"  Instagram API with Instagram Login (recommended, no Facebook Page
             needed). Calls go to graph.instagram.com.
  * "EAA…"   Instagram API with Facebook Login: the Instagram account is
             linked to a Facebook Page. Calls go to graph.facebook.com and the
             Instagram user id is looked up from the Page when not given.

What it can do
    profile   followers, following, posts, and the last day's insights
    posts     the latest posts with likes and comment counts
    comments  the latest comments on recent posts (numbered for replies)
    dms       the latest direct-message conversations
    reply     reply to one of those comments                        (WRITE)
    post      publish a photo (public image URL) or a reel (local
              video file or public video URL)                      (WRITE)

Writes never run from here directly by voice: main.py parks them behind
core/confirm.py and only calls `run_write()` after the user presses CONFIRM.

Config (core/config/api_keys.json, git-ignored):
    "instagram_access_token":   "IGAA…" or "EAA…"
    "instagram_user_id":        optional, looked up automatically
    "instagram_page_id":        optional, Facebook-Login tokens only (for DMs)
    "instagram_graph_version":  optional, default below
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


CONFIG_PATH = _base_dir() / "core" / "config" / "api_keys.json"
DEFAULT_VERSION = "v23.0"
TIMEOUT = 30
REFRESH_AFTER_DAYS = 30          # long-lived tokens last 60 days
PUBLISH_WAIT_SECONDS = 300
VIDEO_EXTS = (".mp4", ".mov", ".m4v")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".heic")

_last_comments: list[dict] = []
_session = requests.Session()


class NotConnected(RuntimeError):
    pass


class GraphError(RuntimeError):
    pass


# ── Config ──────────────────────────────────────────────────────────────────

def _cfg() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_cfg(updates: dict) -> None:
    cfg = _cfg()
    for k, v in updates.items():
        if v in (None, ""):
            cfg.pop(k, None)
        else:
            cfg[k] = v
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)


def save_credentials(token: str = "", user_id: str = "", page_id: str = "") -> list[str]:
    """Persist non-empty fields. Returns the names saved."""
    saved, updates = [], {}
    token = (token or "").strip()
    if token:
        updates["instagram_access_token"] = token
        updates["instagram_token_saved_at"] = int(time.time())
        if token != _cfg().get("instagram_access_token"):
            updates["instagram_user_id"] = ""   # re-discover for the new token
        saved.append("Instagram token")
    if (user_id or "").strip():
        updates["instagram_user_id"] = user_id.strip()
        saved.append("Instagram user id")
    if (page_id or "").strip():
        updates["instagram_page_id"] = page_id.strip()
        saved.append("Facebook Page id")
    if updates:
        _save_cfg(updates)
    return saved


def _token() -> str:
    t = str(_cfg().get("instagram_access_token") or "").strip()
    if not t or "REPLACE_WITH" in t:
        raise NotConnected("Instagram isn't set up yet. Paste your access token in Settings → Social.")
    return t


def is_instagram_login(token: str) -> bool:
    return token.startswith("IG")


def _host(token: str) -> str:
    return "https://graph.instagram.com" if is_instagram_login(token) else "https://graph.facebook.com"


def _version() -> str:
    return str(_cfg().get("instagram_graph_version") or DEFAULT_VERSION)


def is_configured() -> bool:
    try:
        _token()
        return True
    except NotConnected:
        return False


# ── HTTP ────────────────────────────────────────────────────────────────────

def _call(method: str, path: str, params: dict | None = None, token: str | None = None) -> dict:
    token = token or _token()
    url = f"{_host(token)}/{_version()}/{path.lstrip('/')}"
    params = dict(params or {})
    params["access_token"] = token
    try:
        r = _session.request(method, url, params=params if method == "GET" else None,
                             data=params if method != "GET" else None, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise GraphError(f"couldn't reach Instagram ({e.__class__.__name__}).") from e
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400 or "error" in data:
        raise GraphError(_explain(data.get("error") or {}, r.status_code))
    return data


def _explain(err: dict, status: int) -> str:
    code, msg = err.get("code"), err.get("message") or f"HTTP {status}"
    if code == 190:
        return "the Instagram access token has expired or is invalid. Paste a new one in Settings → Social."
    if code in (10, 200) or "permission" in msg.lower():
        return f"the token is missing a permission Instagram needs for this ({msg})."
    if code in (4, 17, 32, 613):
        return "Instagram's rate limit was hit. Try again in a few minutes."
    if code == 9004 or ("media" in msg.lower() and "url" in msg.lower()):
        return f"Instagram couldn't fetch the media. It must be a public https URL ({msg})."
    return msg


def maybe_refresh_token() -> None:
    """Long-lived Instagram-Login tokens last 60 days; extend them quietly
    once they are a month old. Best effort: a failure just keeps the old one."""
    cfg = _cfg()
    token = str(cfg.get("instagram_access_token") or "")
    if not is_instagram_login(token):
        return
    saved_at = int(cfg.get("instagram_token_saved_at") or 0)
    if saved_at and time.time() - saved_at < REFRESH_AFTER_DAYS * 86400:
        return
    try:
        r = _session.get("https://graph.instagram.com/refresh_access_token",
                         params={"grant_type": "ig_refresh_token", "access_token": token},
                         timeout=TIMEOUT)
        new = r.json().get("access_token")
        if r.ok and new:
            _save_cfg({"instagram_access_token": new, "instagram_token_saved_at": int(time.time())})
        elif not saved_at:
            _save_cfg({"instagram_token_saved_at": int(time.time())})
    except Exception:
        pass


def user_id() -> str:
    cfg = _cfg()
    uid = str(cfg.get("instagram_user_id") or "").strip()
    if uid:
        return uid
    token = _token()
    if is_instagram_login(token):
        uid = str(_call("GET", "me", {"fields": "user_id,username"}).get("user_id") or "")
    else:
        pages = _call("GET", "me/accounts",
                      {"fields": "id,name,instagram_business_account{id,username}"}).get("data", [])
        for page in pages:
            iba = page.get("instagram_business_account")
            if iba:
                uid = iba["id"]
                if not cfg.get("instagram_page_id"):
                    _save_cfg({"instagram_page_id": page["id"]})
                break
        if not uid:
            raise NotConnected(
                "No Instagram Business account is linked to the Facebook Pages this token can see. "
                "Link your Instagram to a Facebook Page, or paste your Instagram user id in Settings → Social."
            )
    if uid:
        _save_cfg({"instagram_user_id": uid})
        return uid
    raise NotConnected("I couldn't find your Instagram user id. Paste it in Settings → Social.")


def _n(v: Any) -> str:
    try:
        return f"{int(v):,}"
    except (TypeError, ValueError):
        return "0"


# ── Read actions ────────────────────────────────────────────────────────────

def profile() -> str:
    uid = user_id()
    p = _call("GET", uid, {"fields": "username,followers_count,follows_count,media_count"})
    text = (f"@{p.get('username', '')} has {_n(p.get('followers_count'))} followers, "
            f"follows {_n(p.get('follows_count'))} and has {_n(p.get('media_count'))} posts.")
    insights = _insights(uid)
    if insights:
        text += " In the last day: " + ", ".join(f"{_n(v)} {k}" for k, v in insights.items()) + "."
    return text


def _insights(uid: str) -> dict:
    """Account insights for the last day. Meta renames these often, so ask for
    each metric separately and keep the ones that answer."""
    labels = {"reach": "accounts reached", "views": "views",
              "accounts_engaged": "accounts engaged", "total_interactions": "interactions",
              "profile_views": "profile views"}
    out = {}
    for metric, label in labels.items():
        try:
            data = _call("GET", f"{uid}/insights",
                         {"metric": metric, "period": "day", "metric_type": "total_value"}).get("data", [])
            if data:
                value = (data[0].get("total_value") or {}).get("value")
                if value is None:
                    vals = data[0].get("values") or []
                    value = vals[-1].get("value") if vals else None
                if value is not None:
                    out[label] = value
        except GraphError:
            continue
    return out


def latest_posts(count: int = 5) -> str:
    uid = user_id()
    items = _call("GET", f"{uid}/media", {
        "fields": "id,caption,media_type,timestamp,like_count,comments_count,permalink",
        "limit": max(1, min(count, 25)),
    }).get("data", [])
    if not items:
        return "You have no Instagram posts yet."
    lines = []
    for i, m in enumerate(items, 1):
        cap = (m.get("caption") or "").strip().replace("\n", " ")[:80] or "(no caption)"
        kind = {"VIDEO": "reel", "CAROUSEL_ALBUM": "carousel"}.get(m.get("media_type"), "photo")
        lines.append(f"{i}. {kind}, {_ago(m.get('timestamp'))}: {cap} — "
                     f"{_n(m.get('like_count'))} likes, {_n(m.get('comments_count'))} comments")
    return "Your latest Instagram posts:\n" + "\n".join(lines)


def latest_comments(count: int = 5, posts: int = 5) -> str:
    global _last_comments
    uid = user_id()
    media = _call("GET", f"{uid}/media", {"fields": "id,caption,comments_count",
                                          "limit": posts}).get("data", [])
    found = []
    for m in media:
        if not int(m.get("comments_count") or 0):
            continue
        cap = (m.get("caption") or "your post").strip().split("\n")[0][:40]
        for c in _call("GET", f"{m['id']}/comments",
                       {"fields": "id,text,username,timestamp", "limit": count}).get("data", []):
            found.append({"id": c["id"], "author": c.get("username", ""), "text": c.get("text", ""),
                          "timestamp": c.get("timestamp", ""), "post": cap})
    found.sort(key=lambda c: c["timestamp"], reverse=True)
    _last_comments = found[:count]
    if not _last_comments:
        return "No new comments on your recent Instagram posts."
    lines = [f"{i}. @{c['author']} on \"{c['post']}\": {c['text'][:300]}"
             for i, c in enumerate(_last_comments, 1)]
    return ("Latest Instagram comments (say \"reply to Instagram comment 2 with ...\"):\n"
            + "\n".join(lines))


def latest_dms(count: int = 5) -> str:
    token = _token()
    conv_token = token
    if is_instagram_login(token):
        path = "me/conversations"
    else:
        page = str(_cfg().get("instagram_page_id") or "")
        if not page:
            user_id()                        # discovers and saves the Page id
            page = str(_cfg().get("instagram_page_id") or "")
        if not page:
            raise NotConnected("Reading DMs needs your Facebook Page id in Settings → Social.")
        path = f"{page}/conversations"
        # The Page's conversations need the Page's own token, not the user's.
        conv_token = str(_call("GET", page, {"fields": "access_token"}).get("access_token") or token)
    me = ""
    try:
        me = str(_call("GET", user_id(), {"fields": "username"}).get("username") or "")
    except GraphError:
        pass
    convs = _call("GET", path, {
        "platform": "instagram", "limit": max(1, min(count, 20)),
        "fields": "updated_time,participants,messages.limit(1){message,from,created_time}",
    }, token=conv_token).get("data", [])
    if not convs:
        return "No Instagram DM conversations found."
    lines = []
    for i, c in enumerate(convs, 1):
        people = [p.get("username") or p.get("name") or ""
                  for p in (c.get("participants") or {}).get("data", [])]
        other = next((p for p in people if p and p != me), "someone")
        msgs = (c.get("messages") or {}).get("data", [])
        last = msgs[0] if msgs else {}
        sender = (last.get("from") or {}).get("username", "")
        who = "You" if sender and sender == me else f"@{other}"
        body = (last.get("message") or "(attachment)").strip()[:200]
        lines.append(f"{i}. @{other}, {_ago(c.get('updated_time'))} — {who}: {body}")
    return "Your latest Instagram DMs:\n" + "\n".join(lines)


def _ago(ts: str | None) -> str:
    if not ts:
        return "recently"
    try:
        t = datetime.strptime(ts.replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return "recently"
    s = (datetime.now(timezone.utc) - t).total_seconds()
    if s < 3600:
        return f"{max(1, int(s // 60))} min ago"
    if s < 86400:
        return f"{int(s // 3600)} h ago"
    return f"{int(s // 86400)} d ago"


# ── Write actions (run only after the on-screen CONFIRM) ────────────────────

def resolve_comment(ref: Any) -> dict:
    ref = str(ref or "").strip().lstrip("#")
    if ref.isdigit() and 1 <= int(ref) <= len(_last_comments):
        return _last_comments[int(ref) - 1]
    for c in _last_comments:
        if c["id"] == ref:
            return c
    if len(ref) > 6 and ref.isdigit():
        return {"id": ref, "author": "", "text": ""}
    raise ValueError("Which comment? Ask me to read your Instagram comments first, "
                     "then say the comment number.")


def reply_to_comment(comment_id: str, text: str) -> str:
    _call("POST", f"{comment_id}/replies", {"message": text})
    return "Reply posted on Instagram."


def _media_kind(source: str) -> str:
    low = source.lower().split("?")[0]
    if low.endswith(VIDEO_EXTS):
        return "reel"
    if low.endswith(IMAGE_EXTS):
        return "photo"
    return ""


def plan_post(args: dict) -> dict:
    """Work out what will be posted. Raises ValueError with a spoken sentence."""
    source = str(args.get("path") or args.get("url") or "").strip().strip('"')
    if not source:
        raise ValueError("What should I post? Give me a public image link, or a video file for a reel.")
    is_url = source.lower().startswith(("http://", "https://"))
    kind = str(args.get("kind") or "").lower() or _media_kind(source)
    if kind not in ("photo", "reel"):
        raise ValueError("Is that a photo or a reel? Say which.")
    if is_url:
        if not source.lower().startswith("https://"):
            raise ValueError("Instagram needs an https link for the media.")
        return {"kind": kind, "url": source, "path": "", "caption": str(args.get("caption") or "")}
    p = Path(os.path.expanduser(source))
    if not p.is_file():
        raise ValueError(f"I couldn't find the file {p}.")
    if kind == "photo":
        raise ValueError(
            "Instagram's API can only post photos from a public web link, not from your PC. "
            "Upload the photo somewhere public and give me its https link, or post it as a reel."
        )
    return {"kind": kind, "url": "", "path": str(p), "caption": str(args.get("caption") or "")}


def _wait_ready(container: str, progress=None) -> None:
    deadline = time.monotonic() + PUBLISH_WAIT_SECONDS
    while time.monotonic() < deadline:
        st = _call("GET", container, {"fields": "status_code,status"})
        code = st.get("status_code")
        if code in ("FINISHED", "PUBLISHED"):
            return
        if code in ("ERROR", "EXPIRED"):
            raise GraphError(f"Instagram couldn't process the media ({st.get('status') or code}).")
        if progress:
            progress("Instagram is processing the video…")
        time.sleep(5)
    raise GraphError("Instagram is still processing the video. Try publishing again in a few minutes.")


def publish(plan: dict, progress=None) -> str:
    uid = user_id()
    token = _token()
    params: dict[str, Any] = {"caption": plan["caption"][:2200]}
    if plan["kind"] == "photo":
        params["image_url"] = plan["url"]
    else:
        params["media_type"] = "REELS"
        if plan["url"]:
            params["video_url"] = plan["url"]
        else:
            params["upload_type"] = "resumable"
    created = _call("POST", f"{uid}/media", params)
    container = created["id"]

    if plan["kind"] == "reel" and plan["path"]:
        size = os.path.getsize(plan["path"])
        upload_uri = created.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{_version()}/{container}"
        if progress:
            progress(f"Uploading {size / 1048576:,.1f} MB to Instagram…")
        with open(plan["path"], "rb") as fh:
            r = _session.post(upload_uri, data=fh, timeout=600, headers={
                "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size),
            })
        if not r.ok:
            raise GraphError(f"the video upload was refused ({r.status_code}: {r.text[:200]}).")

    if plan["kind"] == "reel":
        _wait_ready(container, progress)
    media_id = _call("POST", f"{uid}/media_publish", {"creation_id": container}).get("id", "")
    link = ""
    if media_id:
        try:
            link = _call("GET", media_id, {"fields": "permalink"}).get("permalink", "")
        except GraphError:
            pass
    what = "Reel" if plan["kind"] == "reel" else "Photo"
    return f"{what} posted on Instagram{': ' + link if link else ''}."


WRITE_ACTIONS = ("post", "reply")


def is_write(args: dict) -> bool:
    return str(args.get("action") or "").lower() in WRITE_ACTIONS


def describe_write(args: dict) -> tuple[str, str]:
    action = str(args.get("action") or "").lower()
    _token()
    if action == "post":
        plan = plan_post(args)
        src = plan["url"] or plan["path"]
        if plan["path"]:
            src += f"  ({os.path.getsize(plan['path']) / 1048576:,.1f} MB)"
        return (f"Post this {plan['kind']} to Instagram?",
                f"{'File' if plan['path'] else 'Link'}: {src}\n\nCaption:\n{plan['caption'] or '(none)'}")
    if action == "reply":
        text = str(args.get("text") or "").strip()
        if not text:
            raise ValueError("What should the reply say?")
        c = resolve_comment(args.get("comment"))
        quoted = f"@{c['author']}: \"{c['text'][:200]}\"\n\n" if c.get("text") else ""
        return ("Reply to this Instagram comment?", f"{quoted}Your reply:\n{text}")
    raise ValueError(f"Unknown Instagram write action: {action}")


def run_write(args: dict, progress=None) -> str:
    action = str(args.get("action") or "").lower()
    try:
        if action == "post":
            return publish(plan_post(args), progress)
        if action == "reply":
            c = resolve_comment(args.get("comment"))
            return reply_to_comment(c["id"], str(args.get("text") or "").strip())
    except (NotConnected, ValueError) as e:
        return str(e)
    except GraphError as e:
        return f"Instagram {action} failed: {e}"
    return f"Unknown Instagram action: {action}"


def instagram_account(parameters=None, response=None, player=None, **_) -> str:
    """Read-only actions. Writes go through describe_write/run_write."""
    args = dict(parameters or {})
    action = str(args.get("action") or "profile").lower()
    try:
        count = int(args.get("count") or 5)
    except (TypeError, ValueError):
        count = 5
    try:
        maybe_refresh_token()
        if action in ("profile", "stats", "insights"):
            return profile()
        if action in ("posts", "media", "latest_posts"):
            return latest_posts(count)
        if action in ("comments", "read_comments"):
            return latest_comments(count)
        if action in ("dms", "messages", "inbox"):
            return latest_dms(count)
        if action in WRITE_ACTIONS:
            return "That needs your confirmation on screen first."
        return f"I can't do '{action}' on Instagram yet. Try profile, posts, comments, dms, reply or post."
    except NotConnected as e:
        return str(e)
    except GraphError as e:
        return f"Instagram {action} failed: {e}"
