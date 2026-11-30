"""Speaking pace: one tts_speed setting drives every voice engine."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest  # noqa: E402

try:
    from core import tts
except Exception as exc:  # audio libraries missing on this machine
    pytest.skip(f"core.tts unavailable: {exc}", allow_module_level=True)


def test_default_pace_is_brisk():
    assert tts.speech_speed({}) == tts.DEFAULT_SPEECH_SPEED > 1.0
    assert tts.gemini_pace(tts.speech_speed({})).startswith("Speak fast")


def test_speed_maps_to_each_engine():
    assert tts.edge_rate(1.3) == "+30%"
    assert tts.edge_rate(1.0) == "+0%"
    assert tts.edge_rate(0.8) == "-20%"
    assert tts.sapi_rate(1.3) == 3
    assert tts.sapi_rate(5) == 10
    assert tts.gemini_pace(1.0) == ""


def test_bad_or_extreme_speed_is_clamped():
    assert tts.speech_speed({"tts_speed": "fast"}) == tts.DEFAULT_SPEECH_SPEED
    assert tts.speech_speed({"tts_speed": 9}) == 2.0
    assert tts.speech_speed({"tts_speed": 0.1}) == 0.5
