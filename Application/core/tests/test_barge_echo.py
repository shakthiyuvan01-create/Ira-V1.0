"""Barge-in: IRA's own echo must not keep pausing her."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np  # noqa: E402

from core.voice_activity import VadEvent, VoiceActivityDetector  # noqa: E402


class EchoFalseAlarmTests(unittest.TestCase):
    def test_short_burst_counts_as_echo_even_with_hangover(self):
        vad = VoiceActivityDetector()
        # 0.25 s of sound plus the 0.5 s hangover: duration 0.75 s, but only 0.25 s was speech.
        ended = VadEvent(ended=True, duration=0.75)
        self.assertLess(vad.speech_seconds(ended), 0.7)

    def test_real_speech_is_not_echo(self):
        vad = VoiceActivityDetector()
        self.assertGreaterEqual(vad.speech_seconds(VadEvent(ended=True, duration=1.6)), 0.7)

    def test_detector_reports_real_time_duration(self):
        vad = VoiceActivityDetector()
        tone = (3000 * np.sin(np.arange(480) * 2 * np.pi * 300 / 16000)).astype(np.int16).tobytes()
        quiet = np.zeros(480, np.int16).tobytes()
        for _ in range(8):
            vad.process(tone)
            time.sleep(0.03)
        end = None
        for _ in range(25):
            event = vad.process(quiet)
            time.sleep(0.03)
            if event.ended:
                end = event
                break
        self.assertIsNotNone(end)
        self.assertGreaterEqual(end.duration, 0.7)          # what the old check compared
        self.assertLess(vad.speech_seconds(end), 0.7)       # what it should have compared


class OwnVoiceTranscriptTests(unittest.TestCase):
    def setUp(self):
        import types as _types
        sys.modules.setdefault("sounddevice", _types.SimpleNamespace(OutputStream=object))
        from core import tts
        self.tts = tts
        tts._spoken_log.clear()
        tts.note_spoken("You bet! Artificial intelligence is the capability of computational systems "
                        "to perform tasks associated with human intelligence, such as learning.")

    def test_fragment_of_her_own_reply_is_ignored(self):
        self.assertTrue(self.tts.is_own_echo("You bet."))
        self.assertTrue(self.tts.is_own_echo("tasks associated with human intelligence such as"))

    def test_real_requests_get_through(self):
        self.assertFalse(self.tts.is_own_echo("Stop."))
        self.assertFalse(self.tts.is_own_echo("Open Google and search for Reddit"))
        self.assertFalse(self.tts.is_own_echo("what is artificial intelligence used for in hospitals"))

    def test_old_speech_is_forgotten(self):
        self.tts._spoken_log.clear()
        self.tts._spoken_log.append((time.monotonic() - 120, "you bet"))
        self.assertFalse(self.tts.is_own_echo("You bet."))


if __name__ == "__main__":
    unittest.main()
