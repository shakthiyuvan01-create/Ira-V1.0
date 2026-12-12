"""
Text-to-Speech engines for IRA V1.0.

EdgeTTS     – free Microsoft TTS (internet required, no API key)
Kokoro      – fully offline neural TTS (~330 MB model)
ElevenLabs  – cloud API (API key required, best quality)
"""
from __future__ import annotations

import asyncio
import os
import queue as _queue
import re
import threading
import time
from collections import deque
from typing import Callable, Optional

import numpy as np
import sounddevice as sd



# USE_TF=0 stops transformers from importing TensorFlow (saves 4-8 s startup).
# Do NOT set USE_TORCH or USE_JAX explicitly — forcing those values breaks
# transformers' lazy-loader on certain versions, causing AutoModel and other
# classes to vanish from the public namespace.  Auto-detection is reliable.
os.environ.setdefault("USE_TF",                 "0")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


# ---------------------------------------------------------------------------
# Audio playback helpers
# ---------------------------------------------------------------------------

def _to_numpy(samples) -> np.ndarray:
    """Convert samples to float32 numpy array.

    Handles both numpy arrays and PyTorch tensors (Kokoro >= 0.9).

    PyTorch built against numpy 1.x raises RuntimeError('Numpy is not available')
    when numpy 2.x is installed.  The .tolist() fallback always works regardless
    of PyTorch / numpy version pairing.
    """
    if hasattr(samples, "detach"):                  # PyTorch tensor
        t = samples.detach().cpu().float()
        try:
            return t.numpy()                        # fast path (compatible versions)
        except RuntimeError:
            # PyTorch/numpy version mismatch — convert via Python list (always safe)
            return np.asarray(t.tolist(), dtype=np.float32)
    return np.asarray(samples, dtype=np.float32)


def _compress_silence(
    arr: np.ndarray,
    sample_rate: int    = 24_000,
    max_silence_ms: int = 280,    # cap punctuation pauses — brisk but natural rhythm
    threshold: float    = 0.003,  # RMS below this = silence; lower = less clipping
) -> np.ndarray:
    """
    Shorten Kokoro's very long punctuation pauses (1-2 s → ≤280 ms).
    Conservative settings preserve natural prosody; only trims extreme pauses.
    """
    max_samp  = int(max_silence_ms * sample_rate / 1000)
    frame_len = 240                   # ~10 ms at 24 kHz
    out: list[np.ndarray] = []
    silent_acc = 0

    for i in range(0, len(arr), frame_len):
        chunk = arr[i : i + frame_len]
        if np.sqrt(np.mean(chunk ** 2) + 1e-12) < threshold:
            silent_acc += len(chunk)
            if silent_acc <= max_samp:
                out.append(chunk)
        else:
            silent_acc = 0
            out.append(chunk)

    return np.concatenate(out) if out else arr


_level_hook: Optional[Callable[[float], None]] = None


def set_level_hook(hook: Optional[Callable[[float], None]]) -> None:
    """Receive IRA's speech loudness (0..1) while audio plays, e.g. to animate the orb."""
    global _level_hook
    _level_hook = hook


def _emit_level(level: float) -> None:
    hook = _level_hook
    if hook is None:
        return
    try:
        hook(level)
    except Exception:
        pass


def report_levels(samples, sample_rate: int) -> None:
    """Kept for older callers: levels are now reported by play() itself, in step with the audio."""


# ---------------------------------------------------------------------------
# Playback control: stop, pause (barge-in) and shutdown
# ---------------------------------------------------------------------------
#
# Every utterance carries a stop token, the value of _stop_serial when it was
# asked for. stop_playback() bumps the serial, so everything asked for before
# the stop is refused or cut off, including audio that is still being
# downloaded or synthesised when STOP is pressed. A plain Event would be
# cleared again by the next chunk and let stale speech through.
#
# All audio goes through play(), one sound at a time (_audio_lock), on a
# stream owned by the playing thread: PortAudio is only ever started, written,
# aborted and closed from that one thread. Stopping PortAudio from another
# thread crashes the process on Windows (access violation).

_state_lock = threading.Lock()
_audio_lock = threading.Lock()
_stop_serial = 0
_closed = False
_resume = threading.Event()        # cleared while the user is talking over IRA
_resume.set()
_playing = threading.Event()       # set while a sound is actually coming out
_local = threading.local()

_BLOCK_S = 0.04                    # write size; also the worst-case stop delay


def current_token() -> int:
    """The stop token for speech requested now. Pass it to use_token() in the worker thread."""
    with _state_lock:
        return _stop_serial


def use_token(token: Optional[int] = None) -> int:
    """Bind a stop token to this thread; play() calls on this thread honour it."""
    _local.token = current_token() if token is None else token
    return _local.token


def thread_token() -> Optional[int]:
    return getattr(_local, "token", None)


def is_stopped(token: Optional[int] = None) -> bool:
    """True once a stop was requested after `token` (default: this thread's token)."""
    if token is None:
        token = thread_token()
    with _state_lock:
        return _closed or (token is not None and token != _stop_serial)


def stop_playback() -> None:
    """Stop the sound that is playing and cancel all speech already requested. Any thread."""
    global _stop_serial
    with _state_lock:
        _stop_serial += 1
    _resume.set()                  # a paused player must wake up to see the stop
    _emit_level(0.0)


def pause_playback() -> None:
    """Hold IRA's voice (user started talking). Speech already playing waits where it is."""
    _resume.clear()
    _emit_level(0.0)


def resume_playback() -> None:
    _resume.set()


def is_paused() -> bool:
    return not _resume.is_set()


def is_playing() -> bool:
    """True while sound is actually coming out of the speakers (not while paused)."""
    return _playing.is_set()


_out_history: "deque[tuple[float, float]]" = deque(maxlen=64)


def recent_output_rms(window: float = 0.7) -> float:
    """IRA's loudest output over the last `window` seconds, RMS in int16 units.

    The voice detector uses it as the echo reference: a phone mic hears IRA
    with a delay of a few hundred milliseconds, so the latest block alone is not enough.
    """
    cutoff = time.monotonic() - window
    return max((rms for at, rms in tuple(_out_history) if at >= cutoff), default=0.0)


def note_output(rms: float = 3000.0) -> None:
    """For voices played outside play() (Windows SAPI): record that IRA is audible now."""
    _out_history.append((time.monotonic(), float(rms)))
    _emit_level(0.55)              # keeps the orb moving with this voice too


def shutdown(timeout: float = 1.5) -> None:
    """Silence IRA for good: stop everything and refuse any later playback."""
    global _closed
    with _state_lock:
        _closed = True
    stop_playback()
    # Give the playing thread a moment to abort, then close the shared stream.
    if _audio_lock.acquire(timeout=timeout):
        try:
            _close_stream_locked()
        finally:
            _audio_lock.release()


def _as_float32(samples) -> np.ndarray:
    arr = _to_numpy(samples)
    if arr.dtype.kind in "iu":
        arr = arr.astype(np.float32) / 32768.0
    elif arr.dtype != np.float32:
        arr = arr.astype(np.float32)
    if arr.ndim == 1:
        arr = arr.reshape(-1, 1)
    return np.ascontiguousarray(arr)


# Opening a Windows (MME) output stream takes 0.4-0.6 s, and sd.play() opened
# a new one for every sentence: that was the pause between IRA's sentences.
# One stream is kept open and reused while the format stays the same, and is
# closed after a short idle spell so a newly plugged-in headset is picked up.
_stream: Optional[sd.OutputStream] = None
_stream_key: Optional[tuple] = None
_stream_idle_timer: Optional[threading.Timer] = None
_STREAM_IDLE_S = 8.0


def _close_stream_locked() -> None:
    global _stream, _stream_key
    if _stream is not None:
        try:
            _stream.abort(ignore_errors=True)
            _stream.close(ignore_errors=True)
        except Exception:
            pass
    _stream = None
    _stream_key = None


def _close_idle_stream() -> None:
    if _audio_lock.acquire(blocking=False):
        try:
            _close_stream_locked()
        finally:
            _audio_lock.release()


def _stream_for_locked(sample_rate: int, channels: int, device) -> sd.OutputStream:
    global _stream, _stream_key, _stream_idle_timer
    if _stream_idle_timer is not None:
        _stream_idle_timer.cancel()
        _stream_idle_timer = None
    key = (int(sample_rate), int(channels), device)
    if _stream is None or _stream_key != key or _stream.closed:
        _close_stream_locked()
        _stream = sd.OutputStream(samplerate=sample_rate, channels=channels,
                                  dtype="float32", device=device)
        _stream_key = key
    return _stream


def _schedule_idle_close_locked() -> None:
    global _stream_idle_timer
    if _stream is None:
        return
    _stream_idle_timer = threading.Timer(_STREAM_IDLE_S, _close_idle_stream)
    _stream_idle_timer.daemon = True
    _stream_idle_timer.start()


def play(
    samples,
    sample_rate: int,
    device=None,
    stop_event: Optional[threading.Event] = None,
    token: Optional[int] = None,
) -> bool:
    """Play audio to the end, or until stopped. Blocking. Returns True if it played fully.

    Honours stop_playback() (via the stop token), an optional per-engine
    stop_event, pause_playback() for barge-in, and shutdown().
    """
    if token is None:
        token = thread_token()
    if token is None:
        token = current_token()

    def stopped() -> bool:
        return is_stopped(token) or (stop_event is not None and stop_event.is_set())

    if stopped():
        return False
    arr = _as_float32(samples)
    if arr.size == 0:
        return True
    block = max(256, int(sample_rate * _BLOCK_S))
    peak = float(np.percentile(np.abs(arr), 99)) or 1.0

    with _audio_lock:
        if stopped():
            return False
        completed = False
        stream = None
        try:
            stream = _stream_for_locked(sample_rate, arr.shape[1], device)
            stream.start()
            _playing.set()
            pos = 0
            while pos < len(arr):
                if stopped():
                    stream.abort()
                    return False
                if not _resume.is_set():
                    # Barge-in: drop what is buffered so IRA goes quiet at once,
                    # then wait, still listening for STOP, until resumed. The
                    # dropped buffer is replayed, so no words are lost.
                    stream.abort()
                    _playing.clear()
                    _emit_level(0.0)
                    pos = max(0, pos - int(stream.latency * sample_rate) - block)
                    while not _resume.wait(0.05):
                        if stopped():
                            return False
                    if stopped():
                        return False
                    stream.start()
                    _playing.set()
                chunk = arr[pos:pos + block]
                stream.write(chunk)
                rms = float(np.sqrt(np.mean(chunk ** 2)))
                _out_history.append((time.monotonic(), rms * 32768.0))
                _emit_level(min(1.0, rms / (peak * 0.5)))
                pos += block
            stream.stop()          # let the last buffer play out
            completed = True
        except Exception:
            # A device that vanished mid-sentence (headset unplugged): start
            # fresh next time instead of reusing a broken stream.
            _close_stream_locked()
            raise
        finally:
            _playing.clear()
            _emit_level(0.0)
            if _closed:
                _close_stream_locked()
            else:
                _schedule_idle_close_locked()
    return completed


def play_until_stopped(samples, sample_rate: int, device=None) -> bool:
    """Compatibility wrapper around play()."""
    return play(samples, sample_rate, device=device)


def _play_np(samples, sample_rate: int, stop_event: Optional[threading.Event] = None) -> bool:
    """Play float32 mono (or stereo) audio; accepts numpy arrays or PyTorch tensors."""
    return play(samples, sample_rate, stop_event=stop_event)


def _play_audio_bytes(audio_bytes: bytes, stop_event: Optional[threading.Event] = None) -> bool:
    """Decode MP3/WAV/OGG bytes and play them (uses miniaudio)."""
    if is_stopped() or (stop_event is not None and stop_event.is_set()):
        return False
    import miniaudio
    decoded = miniaudio.decode(
        audio_bytes,
        output_format=miniaudio.SampleFormat.FLOAT32,
        nchannels=1,
    )
    samples = np.array(decoded.samples, dtype=np.float32)
    return play(samples, decoded.sample_rate, stop_event=stop_event)


def _play_queue(audio_q: "_queue.Queue", play_item: Callable, cancelled: Callable[[], bool]) -> None:
    """Play queued audio until the None sentinel. After a stop, keep draining so
    the synthesis thread (blocked on a full queue) can see the stop and exit.

    Parts already waiting are joined into one sound: every separate play()
    drains and restarts the audio stream, which left a small gap between
    sentences that made speech sound broken.
    """
    finished = False
    while not finished:
        item = audio_q.get()
        if item is None:
            return
        batch = [item]
        while True:
            try:
                more = audio_q.get_nowait()
            except _queue.Empty:
                break
            if more is None:
                finished = True
                break
            batch.append(more)
        for sound in _join_audio(batch):
            if cancelled():
                break
            play_item(sound)


def _join_audio(batch: list):
    """Join audio parts into as few sounds as possible: arrays, or (array, rate) pairs."""
    if len(batch) == 1:
        return batch
    if isinstance(batch[0], tuple):
        rate = batch[0][1]
        if all(item[1] == rate for item in batch):
            return [(np.concatenate([np.asarray(item[0]).reshape(-1) for item in batch]), rate)]
        return batch       # mixed rates: play them one by one
    return [np.concatenate([np.asarray(item).reshape(-1) for item in batch])]


# ---------------------------------------------------------------------------
# Engines
# ---------------------------------------------------------------------------

_SENTENCE_END = re.compile(r"(?<=[.!?;:])\s+")


def speech_chunks(text: str, first_words: int = 4) -> list[str]:
    """Split speech so the first chunk is short and the rest follow by sentence.

    Local TTS renders roughly at real time on a CPU, so the wait before the
    first sound is about the length of the first chunk. A short opening phrase
    (up to the first comma, or about four words) keeps that wait near a second.
    """
    sentences = [s.strip() for s in _SENTENCE_END.split(str(text or "").strip()) if s.strip()]
    if not sentences:
        return []
    first = sentences[0]
    words = first.split()
    if len(words) > first_words + 3:
        comma = re.search(r",\s+", first)
        cut = len(first[:comma.start()].split()) if comma else 0
        if not (2 <= cut <= first_words + 2):
            cut = first_words
        head, tail = " ".join(words[:cut]), " ".join(words[cut:])
        return [head, tail] + sentences[1:]
    return sentences


# ---------------------------------------------------------------------------
# What IRA said recently: lets the microphone ignore her own voice
# ---------------------------------------------------------------------------

_spoken_log: "deque[tuple[float, str]]" = deque(maxlen=200)
_WORD = re.compile(r"[a-z0-9']+")


def note_spoken(text: str) -> None:
    """Remember text handed to a voice, so a transcript of it can be recognised as echo."""
    words = _WORD.findall(str(text or "").lower())
    if words:
        _spoken_log.append((time.monotonic(), " ".join(words)))


def is_own_echo(transcript: str, window: float = 60.0) -> bool:
    """True when a microphone transcript is just IRA's own recent speech.

    Laptop speakers feed IRA's voice back into the mic. Without this check
    a fragment such as "You bet." was taken as a new request: IRA cut her
    own reply short and then answered herself.
    """
    heard = _WORD.findall(str(transcript or "").lower())
    if not heard:
        return False
    cutoff = time.monotonic() - window
    recent = " ".join(text for at, text in tuple(_spoken_log) if at >= cutoff)
    if not recent:
        return False
    said = set(recent.split())
    found = sum(1 for word in heard if word in said)
    if len(heard) <= 3:
        # Short fragments: every word, in order, somewhere in what she said.
        return f" {' '.join(heard)} " in f" {recent} "
    return found / len(heard) >= 0.8


# ---------------------------------------------------------------------------
# Speaking rate
# ---------------------------------------------------------------------------

DEFAULT_SPEECH_SPEED = 1.2         # brisk but clear; 1.0 is each voice's own pace
MIN_SPEECH_SPEED = 0.7
MAX_SPEECH_SPEED = 1.8


def speech_speed(config: Optional[dict] = None) -> float:
    """The speaking-rate multiplier from settings (1.0 = normal, 1.2 = default)."""
    config = config or {}
    raw = config.get("speech_speed", config.get("tts_speed", DEFAULT_SPEECH_SPEED))
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = DEFAULT_SPEECH_SPEED
    return max(MIN_SPEECH_SPEED, min(MAX_SPEECH_SPEED, value))


def edge_rate(speed: float) -> str:
    """Edge TTS rate string, e.g. 1.2 -> '+20%'."""
    pct = int(round((speed - 1.0) * 100))
    return f"{pct:+d}%"


def sapi_rate(speed: float) -> int:
    """Windows SAPI rate (-10..10); +10 is roughly three times normal speed."""
    return max(-10, min(10, int(round((speed - 1.0) * 10))))


# ---------------------------------------------------------------------------
# Streaming text: speak while the reply is still being written
# ---------------------------------------------------------------------------

# A sentence end may be followed by closing quotes, brackets or Markdown (**bold.**).
_HARD_END = re.compile(r"[.!?;:][\"'”’)\]*_]*(?=\s)|\n")
_COMMA = re.compile(r",(?=\s)")


class SpeechFeed:
    """Reply text that arrives in pieces (LLM token stream), cut into speakable parts.

    The first part is cut as early as it can be spoken naturally: at the
    first sentence end, at a comma after a few words, or after about
    `first_words` words. Later parts are whole sentences. The voice engines
    read parts with get(); synthesis of the opening phrase starts while the
    model is still writing the rest of the answer.

    A ``` code fence stops the feed from emitting: code is never read aloud,
    and the caller speaks a short note about it instead (see has_code).
    """

    _END = object()

    def __init__(self, first_words: int = 6, clean: Optional[Callable[[str], str]] = None,
                 stop_check: Optional[Callable[[], bool]] = None):
        self.first_words = first_words
        self._clean = clean
        self.stop_check = stop_check
        self._buf = ""
        self._q: "_queue.Queue" = _queue.Queue()
        self._lock = threading.Lock()
        self._closed = False
        self._cancelled = False
        self._emitted = 0
        self._front: "deque[str]" = deque()
        self.has_code = False
        self.streamed_final = False           # set when the final answer came through feed()
        self.spoken_any = threading.Event()   # set once the first part was handed to a voice

    # ── producer side ────────────────────────────────────────────────────
    @classmethod
    def from_parts(cls, parts) -> "SpeechFeed":
        feed = cls()
        for part in parts:
            if str(part).strip():
                feed._put(str(part).strip())
        feed.close()
        return feed

    @property
    def emitted(self) -> int:
        return self._emitted

    @property
    def closed(self) -> bool:
        return self._closed

    def feed(self, delta: str) -> None:
        if not delta:
            return
        with self._lock:
            if self._closed or self.has_code:
                return
            self._buf += delta
            if "```" in self._buf:
                # Speak what came before the code, then hold everything else.
                self._buf = self._buf.split("```", 1)[0]
                self.has_code = True
                self._flush_locked()
                return
            self._cut_locked()

    def add(self, piece: str) -> None:
        """Queue a whole part as is (even after a code fence held the stream back)."""
        with self._lock:
            if self._closed:
                return
            self._flush_locked()
            self._put(str(piece or ""))

    def close(self) -> None:
        """No more text: speak whatever is left."""
        with self._lock:
            if self._closed:
                return
            self._flush_locked()
            self._closed = True
        self._q.put(self._END)

    def cancel(self) -> None:
        """Drop everything not yet spoken."""
        with self._lock:
            self._cancelled = True
            self._closed = True
            self._buf = ""
            self._front.clear()
        self._q.put(self._END)

    def _flush_locked(self) -> None:
        self._cut_locked()
        rest = self._buf.strip()
        self._buf = ""
        if rest:
            self._put(rest)

    def _cut_locked(self) -> None:
        while True:
            cut = self._next_cut(self._buf)
            if cut is None:
                return
            piece, self._buf = self._buf[:cut], self._buf[cut:]
            if piece.strip():
                self._put(piece.strip())

    def _next_cut(self, text: str) -> Optional[int]:
        end = _HARD_END.search(text)
        words_before = (lambda i: len(text[:i].split()))
        if self._emitted == 0:
            # Opening phrase: as short as can sound natural.
            limit = self.first_words + 6
            if end is not None and words_before(end.end()) <= limit:
                return end.end()
            comma = _COMMA.search(text)
            if comma and 3 <= words_before(comma.end()) <= limit and (
                end is None or comma.start() < end.start()
            ):
                return comma.end()
            words = list(re.finditer(r"\S+\s", text))
            # Cutting mid-sentence breaks the intonation, so only do it when
            # the sentence is long; short sentences are spoken whole.
            if len(words) >= limit:
                return words[self.first_words + 1].end()
            return None
        if end is not None:
            return end.end()
        # A very long sentence with no end yet: break at a comma so speech keeps flowing.
        if len(text.split()) >= 22:
            commas = [m for m in _COMMA.finditer(text) if words_before(m.end()) >= 10]
            if commas:
                return commas[0].end()
        return None

    def _put(self, piece: str) -> None:
        if self._clean is not None:
            try:
                piece = self._clean(piece)
            except Exception:
                pass
        piece = (piece or "").strip()
        if not piece or not re.search(r"\w", piece):
            return
        self._emitted += 1
        note_spoken(piece)
        self._q.put(piece)

    # ── consumer side ────────────────────────────────────────────────────
    def _stopped(self) -> bool:
        if self._cancelled:
            return True
        check = self.stop_check
        if check is None:
            return False
        try:
            return bool(check())
        except Exception:
            return False

    def prepend(self, parts) -> None:
        """Put parts back in front (they were taken but not spoken)."""
        with self._lock:
            for part in reversed([p for p in parts if p]):
                self._front.appendleft(part)

    def get(self, timeout: Optional[float] = None) -> Optional[str]:
        """Next part; "" if none arrived within `timeout`; None when finished or stopped."""
        with self._lock:
            if self._front:
                return self._front.popleft()
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if self._stopped():
                return None
            wait = 0.05 if deadline is None else max(0.0, min(0.05, deadline - time.monotonic()))
            try:
                item = self._q.get(timeout=wait) if wait > 0 else self._q.get_nowait()
            except _queue.Empty:
                if deadline is not None and time.monotonic() >= deadline:
                    return ""
                continue
            if item is self._END:
                self._q.put(self._END)      # stay finished for later readers
                return None
            return item

    def __iter__(self):
        while True:
            piece = self.get()
            if piece is None:
                return
            yield piece

    def rest_text(self) -> str:
        """Everything not yet taken, waiting for the end of the stream."""
        return " ".join(self)


class EdgeTTSEngine:
    """Microsoft EdgeTTS – free, requires internet."""

    def __init__(self, voice: str = "en-US-GuyNeural", speed: float = DEFAULT_SPEECH_SPEED):
        self.voice = voice
        self.speed = speed

    def speak(self, text: str) -> None:
        if thread_token() is None:
            use_token()
        loop = asyncio.new_event_loop()
        try:
            audio_bytes = loop.run_until_complete(self._synth(text))
        finally:
            loop.close()
        if not audio_bytes:
            # Raise so callers fall through to the next voice instead of silence.
            raise RuntimeError("Edge TTS returned no audio")
        _play_audio_bytes(audio_bytes)

    async def _synth(self, text: str) -> bytes:
        import edge_tts
        comm = edge_tts.Communicate(text, self.voice, rate=edge_rate(self.speed))
        buf  = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                buf.extend(chunk["data"])
        return bytes(buf)


# ---------------------------------------------------------------------------
# Kokoro import helper — auto-upgrades on version-mismatch errors
# ---------------------------------------------------------------------------

# Errors that indicate the installed kokoro uses old transformers classes
# (AlbertModel, AutoModel) that are no longer exported at the top level.
_KOKORO_COMPAT_ERRORS = ("AlbertModel", "AutoModel", "cannot import name")


def _import_kokoro_pipeline():
    """Import KPipeline, auto-upgrading kokoro if a version mismatch is found.

    Old kokoro (<0.9) imports AlbertModel / AutoModel from transformers.
    Newer transformers versions no longer export these at the top level,
    causing an ImportError.  kokoro>=0.9 removed these dependencies.

    When the error is detected we:
      1. Upgrade kokoro to >=0.9 via pip (silent, background)
      2. Flush stale kokoro entries from sys.modules
      3. Re-import — this time it should succeed
    """
    import sys

    def _try_import():
        from kokoro import KPipeline  # noqa: PLC0415
        return KPipeline

    try:
        return _try_import()
    except Exception as first_err:
        err_msg = str(first_err)
        if not any(marker in err_msg for marker in _KOKORO_COMPAT_ERRORS):
            # Unrelated error (kokoro not installed, etc.)
            raise RuntimeError(
                f"Kokoro import failed: {first_err}\n"
                "Run: pip install kokoro>=0.9 soundfile"
            ) from first_err

        # ── Version mismatch: upgrade kokoro silently and retry ──────────
        print("[TTS] Kokoro/transformers version mismatch detected — upgrading kokoro…")
        import subprocess
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "kokoro>=0.9",
             "--upgrade", "--quiet", "--disable-pip-version-check"],
            capture_output=True,
        )
        if result.returncode != 0:
            stderr = result.stderr.decode(errors="replace").strip()
            raise RuntimeError(
                f"Kokoro auto-upgrade failed: {stderr[:200]}\n"
                "Run manually: pip install kokoro>=0.9 soundfile"
            ) from first_err

        # Flush any stale kokoro submodules from the import cache
        stale = [k for k in sys.modules if k == "kokoro" or k.startswith("kokoro.")]
        for key in stale:
            del sys.modules[key]

        print("[TTS] Kokoro upgraded — retrying import…")
        try:
            return _try_import()
        except Exception as retry_err:
            raise RuntimeError(
                f"Kokoro still broken after upgrade: {retry_err}\n"
                "Run manually: pip install --upgrade kokoro transformers"
            ) from retry_err


# Kokoro voice prefix → KPipeline lang_code mapping
_KOKORO_LANG_CODES = {
    "a": "a",   # American English  (af_*, am_*)
    "b": "b",   # British English   (bf_*, bm_*)
    "j": "j",   # Japanese          (jf_*, jm_*)
    "z": "z",   # Mandarin Chinese  (zf_*, zm_*)
    "s": "s",   # Spanish           (sf_*, sm_*)
    "f": "f",   # French            (ff_*, fm_*)
    "h": "h",   # Hindi             (hf_*, hm_*)
    "i": "i",   # Italian           (if_*, im_*)
    "p": "p",   # Brazilian Portuguese
    "r": "r",   # Russian           (rf_*, rm_*)
    "e": "e",   # German            (ef_*, em_*)
}


class KokoroTTSEngine:
    """Fully offline Kokoro neural TTS.

    Model (~330 MB) is downloaded from HuggingFace on first use,
    then cached locally — subsequent starts load from disk.

    Warmup strategy: _init() runs synchronously in the background
    _do_tts() thread (not the UI thread).  After the pipeline loads,
    a dummy inference compiles the PyTorch JIT graph immediately so
    the first real speak() call has zero compilation overhead.
    """

    def __init__(self, voice: str = "af_heart", speed: float = 1.0):
        self.voice     = voice
        self.speed     = speed
        self._pipeline = None
        self._lock     = threading.Lock()
        self._stop_event = threading.Event()
        self._init()   # blocking, but called from background thread

    @property
    def _lang_code(self) -> str:
        prefix = self.voice[0].lower() if self.voice else "a"
        return _KOKORO_LANG_CODES.get(prefix, "a")

    def _init(self) -> None:
        if self._pipeline is not None:
            return

        lang = self._lang_code

        # Prefer GPU — Kokoro on CUDA is ~10x faster than CPU.
        try:
            import torch
            device = "cuda" if torch.cuda.is_available() else "cpu"
            if device == "cpu":
                import os as _os
                # Measured on a 12-thread laptop CPU: 8 threads starts speech
                # about 30% sooner than 4; more than that gains nothing.
                n_threads = max(1, min(8, (_os.cpu_count() or 4) - 2))
                try:
                    torch.set_num_threads(n_threads)
                    torch.set_num_interop_threads(2)
                except RuntimeError:
                    pass
                print(
                    f"[TTS] Kokoro on CPU — for faster speech install CUDA PyTorch:\n"
                    "      pip install torch --index-url https://download.pytorch.org/whl/cu118"
                )
        except Exception:
            device = "cpu"

        print(f"[TTS] Kokoro — loading (lang='{lang}', device='{device}')…")

        KPipeline = _import_kokoro_pipeline()

        def _create_pipeline():
            try:
                return KPipeline(lang_code=lang, device=device)
            except TypeError:
                return KPipeline(lang_code=lang)   # older build — no device param

        try:
            self._pipeline = _create_pipeline()
        except Exception as _first_err:
            # Offline flag set but model not cached yet → clear flags and download once.
            # Keywords cover multiple huggingface_hub error message variants across versions.
            _e = str(_first_err).lower()
            _offline_keywords = (
                "offline", "not found", "cache", "localentry",
                "does not exist", "outgoing", "local_files_only",
            )
            if any(k in _e for k in _offline_keywords):
                print("[TTS] Kokoro model not in local cache — downloading (one-time, internet required)…")
                os.environ.pop("HF_HUB_OFFLINE",      None)
                os.environ.pop("TRANSFORMERS_OFFLINE", None)
                os.environ.pop("HF_DATASETS_OFFLINE",  None)
                try:
                    self._pipeline = _create_pipeline()
                except Exception as _dl_err:
                    raise RuntimeError(
                        f"Kokoro model download failed.\n"
                        f"Internet access is required the first time to download the voice model (~330 MB).\n"
                        f"After the first download it runs fully offline.\n"
                        f"Tip: Switch to EdgeTTS (free, no download) in the Configure panel if offline.\n"
                        f"Details: {_dl_err}"
                    ) from _dl_err
            else:
                raise

        print("[TTS] Kokoro compiling (first-time only)…")
        # Warmup: compiles PyTorch JIT graph so first real speak() call is instant.
        try:
            for _ in self._pipeline("hello", voice=self.voice, speed=self.speed):
                pass
            print("[TTS] Kokoro ready.")
        except Exception as e:
            print(f"[TTS] Kokoro warmup warning: {e}")

    def speak(self, text: str) -> None:
        # A short opening phrase first, then sentence by sentence, so speech
        # starts in about a second instead of after the whole reply has been
        # rendered (Kokoro itself splits only on newlines).
        self.speak_stream(speech_chunks(text))

    def speak_stream(self, parts) -> None:
        """Speak parts (an iterable or a SpeechFeed) as they arrive.

        Part N+1 is synthesised while part N plays, so there is no gap between
        sentences, and the first part starts playing as soon as it is rendered
        even while the LLM is still writing the rest of the reply.
        """
        self._stop_event.clear()
        with self._lock:
            if self._pipeline is None:
                self._init()
        audio_q: "_queue.Queue[np.ndarray | None]" = _queue.Queue(maxsize=4)
        synth_error: list[Exception] = []
        token = thread_token()
        if token is None:
            token = use_token()

        def _cancelled() -> bool:
            return self._stop_event.is_set() or is_stopped(token)

        def _synth():
            try:
                for chunk in parts:
                    if _cancelled():
                        break
                    for _, _, audio in self._pipeline(chunk, voice=self.voice, speed=self.speed):
                        if _cancelled():
                            break
                        if audio is not None:
                            arr = _compress_silence(_to_numpy(audio))
                            if arr.size > 0:
                                audio_q.put(arr)      # blocks if player is slow (backpressure)
            except Exception as exc:
                synth_error.append(exc)
            finally:
                audio_q.put(None)                     # sentinel → player exits

        synth_thread = threading.Thread(target=_synth, daemon=True)
        synth_thread.start()
        _play_queue(audio_q, lambda arr: play(arr, 24000, stop_event=self._stop_event, token=token),
                    _cancelled)
        synth_thread.join(timeout=2.0)
        if synth_error:
            raise synth_error[0]

    def stop(self) -> None:
        self._stop_event.set()   # the playback loop stops the audio on its own thread


class KokoroOnnxEngine:
    """Kokoro voice on ONNX Runtime: the same voices, about twice as fast on a CPU.

    Measured on a 12-thread laptop CPU: first sound after 0.9 s and 0.6 s of
    compute per second of speech, versus 1.8 s and 0.85 s for PyTorch Kokoro.
    Enabled when KOKORO_ONNX_MODEL and KOKORO_ONNX_VOICES point at the model
    files (kept outside Git, for example on D:) and kokoro-onnx is installed.
    """

    _LANGS = {"a": "en-us", "b": "en-gb", "e": "es", "f": "fr-fr", "h": "hi",
              "i": "it", "j": "ja", "p": "pt-br", "z": "cmn"}

    @staticmethod
    def configured() -> bool:
        model = os.getenv("KOKORO_ONNX_MODEL", "").strip()
        voices = os.getenv("KOKORO_ONNX_VOICES", "").strip()
        if not (model and voices and os.path.isfile(model) and os.path.isfile(voices)):
            return False
        import importlib.util
        return importlib.util.find_spec("kokoro_onnx") is not None

    def __init__(self, voice: str = "af_heart", speed: float = 1.0):
        from kokoro_onnx import Kokoro
        self.voice = voice
        self.speed = speed
        self.lang = self._LANGS.get((voice or "a")[0].lower(), "en-us")
        self._stop_event = threading.Event()
        print("[TTS] Kokoro (ONNX) — loading…")
        self._kokoro = Kokoro(os.environ["KOKORO_ONNX_MODEL"], os.environ["KOKORO_ONNX_VOICES"])
        self._kokoro.create("ready", voice=self.voice, speed=self.speed, lang=self.lang)
        print("[TTS] Kokoro (ONNX) ready.")

    def speak(self, text: str) -> None:
        self.speak_stream(speech_chunks(text))

    def speak_stream(self, parts) -> None:
        """Speak parts (an iterable or a SpeechFeed) as they arrive; see KokoroTTSEngine."""
        self._stop_event.clear()
        audio_q: "_queue.Queue[tuple[np.ndarray, int] | None]" = _queue.Queue(maxsize=4)
        synth_error: list[Exception] = []
        token = thread_token()
        if token is None:
            token = use_token()

        def _cancelled() -> bool:
            return self._stop_event.is_set() or is_stopped(token)

        def _synth():
            try:
                for chunk in parts:
                    if _cancelled():
                        break
                    samples, rate = self._kokoro.create(chunk, voice=self.voice,
                                                        speed=self.speed, lang=self.lang)
                    arr = _compress_silence(_to_numpy(samples), sample_rate=int(rate))
                    if arr.size > 0:
                        audio_q.put((arr, rate))
            except Exception as exc:
                synth_error.append(exc)
            finally:
                audio_q.put(None)

        synth_thread = threading.Thread(target=_synth, daemon=True)
        synth_thread.start()
        _play_queue(audio_q, lambda item: play(item[0], item[1], stop_event=self._stop_event,
                                              token=token), _cancelled)
        synth_thread.join(timeout=2.0)
        if synth_error:
            raise synth_error[0]

    def stop(self) -> None:
        self._stop_event.set()   # the playback loop stops the audio on its own thread


class ElevenLabsTTSEngine:
    """ElevenLabs cloud TTS – API key required."""

    def __init__(self, api_key: str, voice_id: str = "pNInz6obpgDQGcFmaJgB",
                 speed: float = DEFAULT_SPEECH_SPEED):
        self.api_key  = api_key
        self.voice_id = voice_id
        self.speed    = speed

    def speak(self, text: str) -> None:
        import requests
        headers = {
            "xi-api-key":   self.api_key,
            "Content-Type": "application/json",
        }
        payload = {
            "text":     text,
            "model_id": "eleven_multilingual_v2",
            # ElevenLabs accepts speed 0.7-1.2.
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.75,
                               "speed": max(0.7, min(1.2, self.speed))},
        }
        resp = requests.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice_id}",
            json=payload, headers=headers, timeout=30,
        )
        resp.raise_for_status()
        _play_audio_bytes(resp.content)


class FishAudioTTSEngine:
    """Fish Audio cloud TTS – API key and model ID required."""

    def __init__(self, api_key: str, model_id: str, speed: float = DEFAULT_SPEECH_SPEED):
        self.api_key  = api_key
        self.model_id = model_id
        self.speed    = speed

    def speak(self, text: str) -> None:
        import requests
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type":  "application/json",
        }
        payload = {
            "text":         text,
            "reference_id": self.model_id,
            "format":       "mp3",
            "normalize":    True,
            "prosody":      {"speed": round(self.speed, 2)},
        }
        resp = requests.post(
            "https://api.fish.audio/v1/tts",
            json=payload, headers=headers, timeout=30,
        )
        resp.raise_for_status()
        _play_audio_bytes(resp.content)


# ---------------------------------------------------------------------------
# Thread-safe player wrapper
# ---------------------------------------------------------------------------

class TTSPlayer:
    """
    Wraps any *Engine. Exposes a blocking speak() method
    meant to be called from a dedicated background thread.
    """

    def __init__(self, engine):
        self._engine  = engine
        self._playing = False
        self._lock    = threading.Lock()

    @property
    def is_playing(self) -> bool:
        return self._playing

    def speak(
        self,
        text:     str,
        on_start: Optional[Callable] = None,
        on_done:  Optional[Callable] = None,
    ) -> None:
        """Synthesise and play text. BLOCKING – call from a dedicated thread."""
        use_token()          # a later stop_playback() cancels this utterance
        try:
            with self._lock:
                self._playing = True
            if on_start:
                on_start()
            self._engine.speak(text)
        except Exception as e:
            print(f"[TTS] Error: {e}")
        finally:
            with self._lock:
                self._playing = False
            if on_done:
                on_done()

    def stop(self) -> None:
        engine_stop = getattr(self._engine, "stop", None)
        if callable(engine_stop):
            engine_stop()
        stop_playback()
        with self._lock:
            self._playing = False


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def create_tts_player(config: dict) -> TTSPlayer:
    engine_name = config.get("tts_engine", "edgetts").lower()
    speed = speech_speed(config)
    if engine_name == "kokoro":
        voice  = config.get("tts_voice", "af_heart")
        engine = None
        if KokoroOnnxEngine.configured():
            try:
                engine = KokoroOnnxEngine(voice=voice, speed=speed)
            except Exception as exc:
                print(f"[TTS] Fast Kokoro (ONNX) unavailable, using PyTorch Kokoro: {exc}")
        if engine is None:
            engine = KokoroTTSEngine(voice=voice, speed=speed)
    elif engine_name == "elevenlabs":
        api_key  = config.get("elevenlabs_api_key", "")
        voice_id = config.get("tts_voice", "pNInz6obpgDQGcFmaJgB")
        engine   = ElevenLabsTTSEngine(api_key=api_key, voice_id=voice_id, speed=speed)
    elif engine_name == "fishaudio":
        api_key  = config.get("fish_audio_api_key", "")
        model_id = config.get("fish_audio_model_id", "")
        engine   = FishAudioTTSEngine(api_key=api_key, model_id=model_id, speed=speed)
    else:   # edgetts (default)
        voice  = config.get("tts_voice", "en-US-GuyNeural")
        engine = EdgeTTSEngine(voice=voice, speed=speed)
    return TTSPlayer(engine)


def speak_parts(engine, parts) -> None:
    """Speak an iterable of parts (or a SpeechFeed) with any engine, in order."""
    stream = getattr(engine, "speak_stream", None)
    if callable(stream):
        stream(parts)
        return
    for part in parts:
        if is_stopped():
            return
        engine.speak(part)
