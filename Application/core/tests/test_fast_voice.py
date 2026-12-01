"""Fast voice: streamed speech parts, speaking rate, and stop while streaming."""
import sys
import threading
import time
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
if "sounddevice" not in sys.modules:          # no audio device needed for these tests
    sys.modules["sounddevice"] = types.SimpleNamespace(OutputStream=object)

import numpy as np  # noqa: E402

from core import tts  # noqa: E402


def stream_in(feed, text, step=3):
    for i in range(0, len(text), step):
        feed.feed(text[i:i + step])


def drain(feed):
    out = []
    while True:
        part = feed.get(timeout=0)
        if not part:
            return out
        out.append(part)


class SpeechFeedTests(unittest.TestCase):
    def test_first_part_is_ready_before_the_reply_is_finished(self):
        feed = tts.SpeechFeed()
        stream_in(feed, "Sure, I can help with that. The weather today is ")
        parts = drain(feed)
        self.assertEqual(parts, ["Sure, I can help with that."])
        stream_in(feed, "sunny and warm. Enjoy it!")
        feed.close()
        self.assertEqual(list(feed), ["The weather today is sunny and warm.", "Enjoy it!"])

    def test_long_opening_sentence_is_cut_after_a_few_words(self):
        feed = tts.SpeechFeed(first_words=6)
        stream_in(feed, "The quick brown fox jumps over the lazy dog and keeps running far away ")
        first = drain(feed)
        self.assertEqual(first, ["The quick brown fox jumps over the lazy"])

    def test_short_opening_sentence_is_not_cut(self):
        feed = tts.SpeechFeed(first_words=6)
        stream_in(feed, "I opened 3D Studio and added a cube for you. Next ")
        self.assertEqual(drain(feed), ["I opened 3D Studio and added a cube for you."])

    def test_comma_opening(self):
        feed = tts.SpeechFeed()
        feed.feed("Good morning Kedasu, here is your summary for today ")
        self.assertEqual(drain(feed), ["Good morning Kedasu,"])

    def test_code_is_never_spoken(self):
        feed = tts.SpeechFeed()
        stream_in(feed, "Here is the script. ```python\nprint('hi')\n``` Run it.")
        feed.add("I wrote the code to hi.py.")
        feed.close()
        self.assertTrue(feed.has_code)
        self.assertEqual(list(feed), ["Here is the script.", "I wrote the code to hi.py."])

    def test_clean_and_stop(self):
        stopped = threading.Event()
        feed = tts.SpeechFeed(clean=lambda s: s.replace("**", ""), stop_check=stopped.is_set)
        feed.feed("**Done.** Next ")
        self.assertEqual(feed.get(timeout=0), "Done.")
        stopped.set()
        self.assertIsNone(feed.get(timeout=1))

    def test_prepend_and_from_parts(self):
        feed = tts.SpeechFeed.from_parts(["b", "c"])
        self.assertEqual(feed.get(), "b")
        feed.prepend(["a", "b"])
        self.assertEqual(feed.rest_text(), "a b c")

    def test_cancel_ends_readers(self):
        feed = tts.SpeechFeed()
        got = []
        reader = threading.Thread(target=lambda: got.extend(feed))
        reader.start()
        feed.cancel()
        reader.join(1)
        self.assertFalse(reader.is_alive())
        self.assertEqual(got, [])


class SmoothPlaybackTests(unittest.TestCase):
    def test_waiting_parts_play_as_one_sound(self):
        import queue
        q = queue.Queue()
        for _ in range(3):
            q.put(np.ones(100, dtype=np.float32))
        q.put(None)
        played = []
        tts._play_queue(q, played.append, lambda: False)
        self.assertEqual([len(p) for p in played], [300])

    def test_parts_with_rates(self):
        joined = tts._join_audio([(np.ones(10), 24000), (np.ones(5), 24000)])
        self.assertEqual(len(joined), 1)
        self.assertEqual(len(joined[0][0]), 15)


class SpeedTests(unittest.TestCase):
    def test_default_is_faster_than_normal(self):
        self.assertEqual(tts.speech_speed({}), tts.DEFAULT_SPEECH_SPEED)
        self.assertGreater(tts.DEFAULT_SPEECH_SPEED, 1.0)

    def test_setting_wins_and_is_clamped(self):
        self.assertEqual(tts.speech_speed({"speech_speed": 1.4}), 1.4)
        self.assertEqual(tts.speech_speed({"tts_speed": 1.1}), 1.1)
        self.assertEqual(tts.speech_speed({"speech_speed": 9}), tts.MAX_SPEECH_SPEED)
        self.assertEqual(tts.speech_speed({"speech_speed": "x"}), tts.DEFAULT_SPEECH_SPEED)

    def test_engine_rates(self):
        self.assertEqual(tts.edge_rate(1.2), "+20%")
        self.assertEqual(tts.edge_rate(0.9), "-10%")
        self.assertEqual(tts.sapi_rate(1.2), 2)
        self.assertEqual(tts.sapi_rate(5), 10)


class FakePipeline:
    def __init__(self, delay=0.0):
        self.delay = delay
        self.calls = []

    def __call__(self, text, voice=None, speed=None):
        self.calls.append((text, speed))
        time.sleep(self.delay)
        yield None, None, np.full(2400, 0.2, dtype=np.float32)


class KokoroStreamTests(unittest.TestCase):
    def setUp(self):
        self.played = []
        self._play = tts.play
        tts.play = lambda arr, rate, stop_event=None, token=None: (
            self.played.append((time.monotonic(), len(arr))) or True
        )

    def tearDown(self):
        tts.play = self._play

    def _engine(self, speed=1.2):
        engine = tts.KokoroTTSEngine.__new__(tts.KokoroTTSEngine)
        engine.voice, engine.speed = "af_heart", speed
        engine._pipeline = FakePipeline()
        engine._lock = threading.Lock()
        engine._stop_event = threading.Event()
        return engine

    def test_speaks_first_part_while_the_llm_is_still_writing(self):
        engine = self._engine()
        feed = tts.SpeechFeed()
        tts.use_token()
        worker = threading.Thread(target=engine.speak_stream, args=(feed,))
        worker.start()
        feed.feed("Hello there. And ")
        deadline = time.monotonic() + 2
        while not self.played and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(self.played, "first phrase should play before the reply is complete")
        self.assertTrue(worker.is_alive())
        feed.feed("more text.")
        feed.close()
        worker.join(2)
        self.assertEqual([c[0] for c in engine._pipeline.calls], ["Hello there.", "And more text."])
        self.assertTrue(all(speed == 1.2 for _, speed in engine._pipeline.calls))

    def test_stop_ends_a_streaming_reply(self):
        engine = self._engine()
        tts.use_token()
        token = tts.current_token()
        feed = tts.SpeechFeed(stop_check=lambda: tts.is_stopped(token))
        worker = threading.Thread(target=lambda: (tts.use_token(token), engine.speak_stream(feed)))
        worker.start()
        feed.feed("One. ")
        time.sleep(0.2)
        tts.stop_playback()                    # STOP button / barge-in cut
        worker.join(2)
        self.assertFalse(worker.is_alive(), "speech must end after STOP even though the feed never closed")

    def test_plain_text_still_uses_short_opening(self):
        engine = self._engine()
        tts.use_token()
        engine.speak("Absolutely, here is a much longer answer that keeps going for a while. Second.")
        self.assertLessEqual(len(engine._pipeline.calls[0][0].split()), 4)


if __name__ == "__main__":
    unittest.main()
