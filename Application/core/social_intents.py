"""Instagram and YouTube by voice, matched without a model round trip.

    "read my YouTube comments"              -> youtube_account  comments
    "how many subscribers do I have"        -> youtube_account  stats
    "show my latest YouTube videos"         -> youtube_account  videos
    "upload this video to YouTube"          -> youtube_account  upload   (confirm)
    "reply to comment 2 with thank you"     -> whichever platform was read last
    "read my Instagram DMs"                 -> instagram_account dms
    "post this photo to Instagram"          -> instagram_account post    (confirm)

Anything looser ("tell my followers on Insta that ...") is left to the model,
which has the same two tools. Writes are never run from here: main.py parks
them behind the on-screen confirmation.
"""
from __future__ import annotations

import re

YT = r"(?:you\s*tube|yt)"
IG = r"(?:insta(?:gram)?|ig)"
_LEAD = (r"^\s*(?:(?:hey|hi|ok|okay)\s+)?(?:ira\s*[,:;]?\s+)?"
         r"(?:please\s+|can\s+you\s+|could\s+you\s+|would\s+you\s+)?")
_READ = r"(?:read(?:\s+out)?|show|check|get|list|tell\s+me|what\s+are|any)\s+(?:me\s+)?"
_MY = r"(?:(?:my|the)\s+)?(?:(?:latest|new|recent|last)\s+)?"
_END = r"\s*(?:please|now|for\s+me)?\s*[.!?]?\s*$"

# Which platform's comments were read most recently ("reply to comment 2").
_last_platform = ""


def _rx(body: str) -> re.Pattern:
    return re.compile(_LEAD + body + _END, re.IGNORECASE)


_RULES: list[tuple[re.Pattern, str, dict]] = [
    # YouTube
    (_rx(rf"connect\s+(?:to\s+)?(?:my\s+)?{YT}(?:\s+account|\s+channel)?"), "youtube_account", {"action": "connect"}),
    (_rx(rf"(?:{_READ})?{_MY}{YT}\s+comments"), "youtube_account", {"action": "comments"}),
    (_rx(rf"(?:{_READ})?{_MY}comments\s+on\s+(?:my\s+)?{YT}(?:\s+(?:channel|videos))?"),
     "youtube_account", {"action": "comments"}),
    (_rx(rf"(?:{_READ})?{_MY}{YT}\s+(?:channel\s+)?(?:stats|statistics|analytics|numbers|subscribers?(?:\s+count)?)"),
     "youtube_account", {"action": "stats"}),
    (_rx(rf"how\s+many\s+(?:subscribers|subs|views)\s+(?:do\s+i\s+have|have\s+i\s+got|does\s+my\s+channel\s+have)"
         rf"(?:\s+on\s+{YT})?"), "youtube_account", {"action": "stats"}),
    (_rx(rf"(?:{_READ})?{_MY}{YT}\s+(?:videos|uploads)"), "youtube_account", {"action": "videos"}),
    # Instagram
    (_rx(rf"(?:{_READ})?{_MY}{IG}\s+(?:dms?|direct\s+messages|messages|inbox)"), "instagram_account", {"action": "dms"}),
    (_rx(rf"(?:{_READ})?{_MY}(?:dms?|direct\s+messages|messages)\s+on\s+{IG}"), "instagram_account", {"action": "dms"}),
    (_rx(rf"(?:{_READ})?{_MY}{IG}\s+comments"), "instagram_account", {"action": "comments"}),
    (_rx(rf"(?:{_READ})?{_MY}comments\s+on\s+(?:my\s+)?{IG}(?:\s+posts)?"), "instagram_account", {"action": "comments"}),
    (_rx(rf"(?:{_READ})?{_MY}{IG}\s+(?:stats|statistics|insights|analytics|numbers|followers?(?:\s+count)?|profile)"),
     "instagram_account", {"action": "profile"}),
    (_rx(rf"how\s+many\s+followers\s+(?:do\s+i\s+have|have\s+i\s+got)\s+on\s+{IG}"),
     "instagram_account", {"action": "profile"}),
    (_rx(rf"(?:{_READ})?{_MY}{IG}\s+posts"), "instagram_account", {"action": "posts"}),
]

_UPLOAD_YT = _rx(
    rf"(?:upload|post|publish|put)\s+(?P<what>this\s+video|the\s+video|my\s+(?:latest\s+|last\s+|new\s+)?video|"
    rf"(?:the\s+)?(?:latest|last|newest)\s+video|it|\"?(?P<path>[A-Za-z]:\\[^\"]+?|/[^\"]+?)\"?)"
    rf"\s+(?:to|on)\s+(?:my\s+)?{YT}(?:\s+as\s+(?P<privacy>private|unlisted|public))?"
    rf"(?:\s+(?:titled|called|with\s+(?:the\s+)?title)\s+(?P<title>.+?))?"
)
_POST_IG = _rx(
    rf"(?:post|upload|share|publish|put)\s+(?:this|the|my|a)?\s*(?P<kind>photo|picture|pic|image|reel|video)?"
    rf"\s*(?P<src>https://\S+|[A-Za-z]:\\\S.*?|/\S.*?)?"
    rf"\s+(?:to|on)\s+(?:my\s+)?{IG}"
    rf"(?:\s+(?:with\s+(?:the\s+)?caption|captioned|saying)\s+(?P<caption>.+?))?"
)
_REPLY = _rx(
    rf"reply\s+to\s+(?:the\s+)?(?:(?P<plat>{YT}|{IG})\s+)?comment\s+(?:number\s+)?(?P<num>\d+|one|two|three|four|five|"
    rf"six|seven|eight|nine|ten|first|second|third|fourth|fifth)"
    rf"(?:\s+on\s+(?P<plat2>{YT}|{IG}))?\s*(?:,|:)?\s*(?:with|saying|and\s+say)\s+(?P<text>.+?)"
)
_NUMBERS = {"one": 1, "first": 1, "two": 2, "second": 2, "three": 3, "third": 3, "four": 4,
            "fourth": 4, "five": 5, "fifth": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def _platform(word: str | None) -> str:
    if not word:
        return ""
    return "youtube_account" if re.fullmatch(YT, word, re.IGNORECASE) else "instagram_account"


def match(text: str) -> tuple[str, dict] | None:
    """(tool name, args) for a social command, else None."""
    global _last_platform
    text = str(text or "").strip()
    if not text:
        return None

    for rx, tool, args in _RULES:
        if rx.match(text):
            if args["action"] == "comments":
                _last_platform = tool
            return tool, dict(args)

    m = _UPLOAD_YT.match(text)
    if m:
        args = {"action": "upload"}
        if m.group("path"):
            args["path"] = m.group("path").strip()
        if m.group("privacy"):
            args["privacy"] = m.group("privacy").lower()
        if m.group("title"):
            args["title"] = m.group("title").strip().strip("\"'")
        return "youtube_account", args

    m = _POST_IG.match(text)
    if m:
        args = {"action": "post"}
        kind = (m.group("kind") or "").lower()
        if kind:
            args["kind"] = "reel" if kind in ("reel", "video") else "photo"
        if m.group("src"):
            args["path"] = m.group("src").strip().strip("\"'")
        if m.group("caption"):
            args["caption"] = m.group("caption").strip().strip("\"'")
        return "instagram_account", args

    m = _REPLY.match(text)
    if m:
        tool = _platform(m.group("plat") or m.group("plat2")) or _last_platform
        if not tool:
            return None
        num = m.group("num").lower()
        return tool, {"action": "reply", "comment": str(_NUMBERS.get(num, num)),
                      "text": m.group("text").strip().strip("\"'")}
    return None


def note_platform(tool: str, action: str) -> None:
    """Remember the platform when the model (not this matcher) read comments."""
    global _last_platform
    if action in ("comments", "read_comments"):
        _last_platform = tool
