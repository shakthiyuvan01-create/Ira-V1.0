"""Hand-gesture control for IRA 3D Studio.

Reuses IRA's MediaPipe hand tracker (actions/hand_gesture_control.HandTracker)
and streams each frame's hand poses to the studio page, which moves, rotates
and scales objects with them. The camera loop only measures hands; all motion
smoothing happens in the page at the display's refresh rate, so objects glide
at 60 fps even though a webcam delivers about 30 frames a second.

Gestures (shown in the studio's Gesture panel too):
  pinch or fist on an object  grab it; move your hand left/right/up/down to
                              move it, closer/further to pull or push it,
                              twist your wrist to spin it
  open hand                   let go (the move is saved; Ctrl+Z undoes it)
  both hands holding          spread/close them to scale, turn them to rotate
  pinch or fist on empty space  orbit the camera
"""
from __future__ import annotations

import platform
import threading
import time
from typing import Callable

from core.gesture_utils import HandPoseTracker


class StudioGestureService:
    """Webcam -> hand poses -> push(payload) on a background thread."""

    def __init__(self, push: Callable[[dict], None],
                 on_status: Callable[[str], None] | None = None,
                 camera_id: int = 0) -> None:
        self._push = push
        self._on_status = on_status
        self._camera_id = camera_id
        self._running = False
        self._thread: threading.Thread | None = None
        self.error: str = ""

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self.error = ""
        self._thread = threading.Thread(target=self._loop, daemon=True, name="StudioGesture")
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None

    def _status(self, text: str) -> None:
        if self._on_status:
            try:
                self._on_status(text)
            except Exception:
                pass

    def _fail(self, text: str) -> None:
        self.error = text
        self._running = False
        self._status(text)

    def _loop(self) -> None:
        try:
            import cv2
            from actions.hand_gesture_control import HandTracker
        except Exception as exc:
            self._fail(f"Hand tracking is not installed ({exc}).")
            return

        backend = cv2.CAP_DSHOW if platform.system() == "Windows" else cv2.CAP_ANY
        cap = cv2.VideoCapture(self._camera_id, backend)
        if not cap.isOpened():
            self._fail("I can't open the webcam. Close other apps or IRA features using it.")
            return
        # Small frames and a 1-frame buffer keep hand-to-screen lag low.
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv2.CAP_PROP_FPS, 60)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        tracker = None
        try:
            # model_complexity=0 is MediaPipe's fast model: ~2x quicker on CPU
            # and accurate enough for palm position and pinch.
            tracker = HandTracker(max_hands=2, min_detection_confidence=0.6, model_complexity=0)
        except Exception as exc:
            cap.release()
            self._fail(f"Hand tracking could not start ({exc}).")
            return

        poses = HandPoseTracker()
        self._status("Gesture mode on.")
        had_hands = True
        misses = 0
        try:
            while self._running:
                ok, frame = cap.read()
                if not ok:
                    misses += 1
                    if misses > 60:
                        self._fail("The webcam stopped sending video.")
                        break
                    time.sleep(0.01)
                    continue
                misses = 0
                frame = cv2.flip(frame, 1)  # mirror, so moving right moves right
                hands = tracker.process(frame)
                landmark_lists = [h.landmark if hasattr(h, "landmark") else h for h in hands]
                current = poses.update(landmark_lists)
                if not current and not had_hands:
                    continue  # nothing new to say; don't flood the page
                had_hands = bool(current)
                for pose, lms in zip(current, landmark_lists):
                    pose["pts"] = [round(v, 3) for p in lms for v in (p.x, p.y)]
                self._push({"t": round(time.monotonic(), 3), "hands": current})
        except Exception as exc:
            self._fail(f"Gesture mode stopped: {exc}")
        finally:
            try:
                cap.release()
            except Exception:
                pass
            try:
                tracker.close()
            except Exception:
                pass
            self._running = False
