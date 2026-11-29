"""Intent matching for live webcam vision (no camera or network needed)."""
import time

from actions import camera_vision as cv


LOOK = [
    "What are you seeing through my camera?",
    "what is you are seeing through my camera",
    "what do you see through my camera",
    "look at me through the camera",
    "Look at me",
    "what am I wearing",
    "who is in front of the camera",
    "what are you seeing",
    "can you see me",
]
NOT_CAMERA = [
    "what's on my screen",
    "what do you see on my screen",
    "how many calories in my food",
    "open youtube",
    "what time is it",
    "who are you",
]


def test_camera_questions_route_to_look():
    for text in LOOK:
        assert cv.match(text) == {"action": "look", "detail": False}, text


def test_detail_requests():
    assert cv.match("describe me in detail") == {"action": "look", "detail": True}
    assert cv.match("describe what you see in detail")["detail"] is True


def test_screen_food_and_chat_are_left_alone():
    for text in NOT_CAMERA:
        assert cv.match(text) is None, text


def test_follow_up_only_right_after_a_look():
    cv._last_look = 0.0
    assert cv.match("and now?") is None
    cv._last_look = time.monotonic()
    assert cv.match("and now?") == {"action": "look", "detail": False}
    assert cv.match("what about now") == {"action": "look", "detail": False}


def test_watch_commands():
    assert cv.match("keep watching")["action"] == "watch"
    assert cv.match("stop watching the camera")["action"] == "stop"


def test_camera_error_is_spoken_not_raised(monkeypatch):
    def fail():
        raise cv.CameraError("I can't open your webcam.")
    monkeypatch.setattr(cv, "capture_frame", fail)
    assert cv.look("what do you see") == "I can't open your webcam."
