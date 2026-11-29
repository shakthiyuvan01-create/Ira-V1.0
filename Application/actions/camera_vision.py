"""Live webcam vision: "Ira, what are you seeing through my camera?"

One voice route for every way of asking IRA to look through the webcam:
"what do you see", "look at me", "what am I wearing", "who is in front of the
camera", "describe me in detail", and follow-ups such as "and now?" that grab a
fresh frame. "Keep watching" holds the camera open and speaks only when the
scene changes; "stop watching" ends it.

It reuses the existing plumbing and adds none of its own:
  * frames come from actions.screen_processor (same OpenCV capture as food_nutrition)
  * answers come from core.vision.describe (Gemini, OpenRouter, Groq, custom, Ollama)
Food and calorie questions are left to actions.food_nutrition.
"""
from __future__ import annotations

import base64
import re
import threading
import time

# ── Intent matching ──────────────────────────────────────────────────────────

_CAMERA = r"(?:web\s*cam|webcam|camera|cam)"
_LOOK_PATTERNS = [
    rf"\b(?:what|who)\b.*\b(?:see|seeing|looking\s+at|watching)\b.*\b{_CAMERA}\b",
    rf"\b(?:look|see|check|peek)\b.*\b(?:through|with|using|in|on)\s+(?:my|the|your)\s+{_CAMERA}\b",
    rf"\b(?:look\s+at|see|check|show)\s+(?:my|the)\s+{_CAMERA}\b",
    rf"\b(?:open|use|turn\s+on|switch\s+on)\s+(?:my|the|your)\s+{_CAMERA}\b.*\b(?:see|look|tell)\b",
    rf"\b(?:who|what)(?:'s|\s+is|\s+are)\b.*\bin\s+front\s+of\s+(?:my|the|your)?\s*(?:{_CAMERA}|me|you)\b",
    r"^\s*(?:(?:can|could)\s+you\s+)?(?:tell\s+me\s+)?what\s+(?:are\s+you|do\s+you|can\s+you)\s+(?:see|seeing)\b",
    r"\b(?:look\s+at\s+me|can\s+you\s+see\s+me|do\s+you\s+see\s+me|are\s+you\s+seeing\s+me|see\s+me\s+now)\b",
    r"\bwhat\s+am\s+i\s+(?:wearing|holding|doing|showing(?:\s+you)?)\b",
    r"\bwhat(?:'s|\s+is)\s+in\s+my\s+hands?\b",
    r"\bhow\s+do\s+i\s+look\b",
    r"\bdescribe\s+(?:me|myself|what\s+you\s+(?:see|are\s+seeing)|my\s+(?:room|surroundings|face|outfit|clothes))\b",
]
_LOOK_RE = [re.compile(p, re.IGNORECASE) for p in _LOOK_PATTERNS]
_FOLLOW_UP_RE = re.compile(
    r"^\s*(?:and\s+)?(?:now|what\s+about\s+now|how\s+about\s+now|and\s+now|look\s+again|"
    r"check\s+again|again|one\s+more\s+time|what\s+now|how\s+about\s+this|and\s+this|"
    r"what\s+about\s+this|now\s+what)\s*[?.!]*\s*$",
    re.IGNORECASE,
)
_WATCH_RE = re.compile(r"\b(?:keep|start|continue)\s+(?:watching|looking)\b|\bwatch\s+me\b", re.IGNORECASE)
_STOP_RE = re.compile(r"\b(?:stop|end|quit)\s+(?:watching|looking)\b|\bstop\s+(?:the\s+)?(?:camera|webcam)\b",
                      re.IGNORECASE)
_DETAIL_RE = re.compile(r"\b(?:in\s+detail|detailed|more\s+detail|describe\s+everything|full\s+description|"
                        r"everything\s+you\s+see)\b", re.IGNORECASE)
_NOT_CAMERA_RE = re.compile(r"\b(?:screen|monitor|display|desktop|calorie|calories|nutrition|"
                            r"food|meal|image\s+file|picture\s+file|photo\s+file)\b", re.IGNORECASE)

_WAKE_RE = re.compile(r"^\s*(?:(?:hey|hi|ok|okay)\s+)?(?:the\s+ira|ira|aira|iris)\b\s*[,;:.!]?\s*", re.IGNORECASE)

FOLLOW_UP_WINDOW = 120.0  # seconds after a camera look in which "and now?" means "look again"
_last_look = 0.0


def match(text: str) -> dict | None:
    """Return {"action": "look"|"watch"|"stop", "detail": bool} for a camera request, else None."""
    t = (text or "").strip()
    if not t:
        return None
    if _STOP_RE.search(t) and (watcher.running or re.search(_CAMERA, t, re.IGNORECASE)):
        return {"action": "stop", "detail": False}
    if _NOT_CAMERA_RE.search(t):
        return None
    detail = bool(_DETAIL_RE.search(t))
    if _WATCH_RE.search(t):
        return {"action": "watch", "detail": False}
    if any(r.search(t) for r in _LOOK_RE):
        return {"action": "look", "detail": detail}
    if _FOLLOW_UP_RE.match(t) and (time.monotonic() - _last_look) < FOLLOW_UP_WINDOW:
        return {"action": "look", "detail": detail}
    return None


# ── Capture ──────────────────────────────────────────────────────────────────

class CameraError(RuntimeError):
    """A capture problem with a sentence IRA can say out loud."""


def _friendly(exc: Exception) -> str:
    text = str(exc)
    if "not installed" in text:
        return "I can't use the webcam because OpenCV isn't installed. Run pip install opencv-python and try again."
    if "could not be opened" in text:
        return ("I can't open your webcam. It may be unplugged, blocked in Windows camera privacy settings, "
                "or in use by another app like Zoom, Teams, or hand-gesture control.")
    if "no frame" in text:
        return ("Your webcam opened but didn't send a picture. Another app may be using it, "
                "or the privacy shutter is closed.")
    return f"I couldn't get a picture from your webcam: {text}"


def capture_frame() -> tuple[bytes, str]:
    """One fresh JPEG from the default webcam (or the watcher's live frame while watching)."""
    if watcher.running:
        frame = watcher.latest_jpeg()
        if frame:
            return frame, "image/jpeg"
    from actions import screen_processor as sp
    try:
        return sp._capture_camera()
    except Exception as first:
        if "not installed" in str(first):
            raise CameraError(_friendly(first)) from first
        # The saved camera index may be stale (camera unplugged or renumbered): re-detect once.
        try:
            old = sp._get_camera_index()
            if sp._detect_camera_index() != old:
                return sp._capture_camera()
        except Exception:
            pass
        raise CameraError(_friendly(first)) from first


# ── Asking the vision chain ──────────────────────────────────────────────────

def _prompt(question: str, detail: bool) -> str:
    length = ("Describe what you see in detail, in up to six spoken sentences."
              if detail else "Answer in one or two short spoken sentences.")
    return (
        "You are IRA, a voice assistant looking at the user live through their webcam. "
        "The person in the frame is almost certainly the user, so speak to them as 'you'. "
        f"{length} Plain speech only: no lists, no markdown, no preamble like 'In this image'. "
        "Don't call the user by any name and don't guess anyone's name; describe people instead. Don't ask questions back. If the picture is dark or blurry, say so.\n"
        f"The user said: {question.strip() or 'What do you see?'}"
    )


def _short(answer: str, sentences: int = 2) -> str:
    """Keep spoken answers to two sentences; slow local models often ramble or ask questions."""
    parts = re.split(r"(?<=[.!?])\s+", " ".join(answer.split()))
    kept = [p for p in parts if len(p.split()) >= 4 and not p.rstrip().endswith("?")][:sentences]
    return " ".join(kept) or " ".join(parts[:sentences])


def look(question: str = "", detail: bool | None = None) -> str:
    """Grab one webcam frame and answer the question about it. Always returns speakable text."""
    global _last_look
    from core import vision
    question = _WAKE_RE.sub("", question or "")
    if detail is None:
        detail = bool(_DETAIL_RE.search(question))
    if _FOLLOW_UP_RE.match(question or ""):
        question = "What do you see now? Mention what changed if anything obvious did."
    try:
        data, mime = capture_frame()
    except CameraError as exc:
        return str(exc)
    _last_look = time.monotonic()
    try:
        answer = vision.describe(_prompt(question, detail), base64.b64encode(data).decode("ascii"), mime)
        return answer.strip() if detail else _short(answer)
    except Exception as exc:
        print(f"[CameraVision] vision failed: {exc}")
        return ("I got a picture from your webcam, but none of my vision services answered just now. "
                "Please try again in a minute.")


# ── "Keep watching" ──────────────────────────────────────────────────────────

class _Watcher:
    """Holds the webcam open and speaks only when the scene changes meaningfully."""

    INTERVAL = 3.0          # seconds between frames
    MIN_GAP = 10.0          # seconds between spoken updates
    CHANGE = 14.0           # mean pixel difference (0-255) on a tiny grey thumbnail
    MAX_SECONDS = 15 * 60   # stop on its own after 15 minutes

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._jpeg: bytes | None = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def latest_jpeg(self) -> bytes | None:
        with self._lock:
            return self._jpeg

    def start(self, speak) -> str:
        if self.running:
            return "I'm already watching. Say stop watching when you're done."
        from actions import screen_processor as sp
        if not sp._CV2:
            return _friendly(RuntimeError("not installed"))
        cap = sp.cv2.VideoCapture(sp._get_camera_index(), sp._cv2_backend())
        if not cap.isOpened():
            cap.release()
            return _friendly(RuntimeError("could not be opened"))
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(cap, speak), daemon=True,
                                        name="IRA-camera-watch")
        self._thread.start()
        return "Okay, I'm watching through your camera. I'll speak up when something changes. Say stop watching to end."

    def stop(self) -> str:
        if not self.running:
            return "I wasn't watching the camera."
        self._stop.set()
        self._thread.join(timeout=5)
        return "Okay, I've stopped watching."

    def _run(self, cap, speak) -> None:
        import numpy as np
        from actions import screen_processor as sp
        from core import vision
        cv2 = sp.cv2
        started = time.monotonic()
        baseline = None
        last_said = ""
        last_spoken_at = 0.0
        failures = 0
        try:
            for _ in range(10):
                cap.read()
            while not self._stop.is_set() and time.monotonic() - started < self.MAX_SECONDS:
                ok, frame = cap.read()
                if not ok or frame is None:
                    failures += 1
                    if failures >= 5:
                        speak("I lost the webcam picture, so I've stopped watching.")
                        return
                    self._stop.wait(self.INTERVAL)
                    continue
                failures = 0
                ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok:
                    with self._lock:
                        self._jpeg = buf.tobytes()
                small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (32, 24)).astype(np.float32)
                changed = baseline is None or float(np.mean(np.abs(small - baseline))) > self.CHANGE
                if changed and time.monotonic() - last_spoken_at >= self.MIN_GAP and ok:
                    prompt = (_prompt("What do you see?", False) if baseline is None else
                              "You are IRA, watching the user live through their webcam. Earlier you said: "
                              f"\"{last_said}\". In one short spoken sentence, say what has meaningfully changed. "
                              "If nothing important changed (only lighting, small movements or noise), "
                              "reply exactly: NO_CHANGE")
                    try:
                        answer = vision.describe(prompt, base64.b64encode(buf.tobytes()).decode("ascii"),
                                                 "image/jpeg").strip()
                    except Exception as exc:
                        print(f"[CameraVision] watch describe failed: {exc}")
                        answer = "NO_CHANGE"
                    baseline = small
                    if answer and "NO_CHANGE" not in answer.upper() and not self._stop.is_set():
                        last_said, last_spoken_at = answer, time.monotonic()
                        speak(answer)
                self._stop.wait(self.INTERVAL)
            if not self._stop.is_set():
                speak("I've been watching for fifteen minutes, so I've stopped. Say keep watching to start again.")
        finally:
            cap.release()
            with self._lock:
                self._jpeg = None


watcher = _Watcher()


def handle(text: str, speak=None) -> str | None:
    """Run a camera request if the text is one; None means it isn't a camera request."""
    intent = match(text)
    if not intent:
        return None
    if intent["action"] == "stop":
        return watcher.stop()
    if intent["action"] == "watch":
        return watcher.start(speak or (lambda _t: None))
    return look(text, intent["detail"])
