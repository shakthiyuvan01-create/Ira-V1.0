"""
Voice activity detection for barge-in: notice the user talking over IRA.

Energy alone misfires on fans, keyboard clicks and phone-mic hiss, so a frame
counts as speech only when it is loud relative to an adaptive noise floor and
carries most of its energy in the voice band (about 90-4000 Hz). Phone
microphones (Phone Link, a Wi-Fi/USB mic app) arrive with very different gain
and their own noise suppression, which is why every threshold is relative to
levels this detector learns, never an absolute loudness.

While IRA is talking the microphone also hears her through the speakers, and
her voice is speech too. So the detector also learns the echo coupling, how
loud the mic gets per unit of IRA's output, and while IRA plays it only counts
sound clearly louder than the echo it predicts. The reference is the loudest
output of the last ~0.7 s, which covers the delay of a phone mic over Wi-Fi.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np


@dataclass
class VadEvent:
    started: bool = False      # the user just began speaking
    ended: bool = False        # the user just went quiet
    speaking: bool = False     # the user is speaking now
    duration: float = 0.0      # seconds of the current utterance so far


class VoiceActivityDetector:
    """Frame-by-frame speech detector for 16 kHz int16 mono audio."""

    def __init__(
        self,
        sample_rate: int = 16_000,
        onset_s: float = 0.18,        # speech this long before it counts
        hangover_s: float = 0.5,      # silence this long before speech ends
        snr: float = 3.0,             # loudness over the noise floor that counts as speech
        echo_margin: float = 2.2,     # loudness over IRA's predicted echo that counts
        min_rms: float = 220.0,       # never treat anything quieter as speech (int16 units)
        voice_ratio: float = 0.6,     # share of energy that must sit in the voice band
        coupling: float = 0.6,        # starting guess of mic level per unit of IRA's output
    ):
        self.sample_rate = sample_rate
        self.onset_s = onset_s
        self.hangover_s = hangover_s
        self.snr = snr
        self.echo_margin = echo_margin
        self.min_rms = min_rms
        self.voice_ratio = voice_ratio
        self.coupling = coupling

        self.noise_floor = 300.0
        self._voiced_s = 0.0
        self._silent_s = 0.0
        self._speaking = False
        self._started_at = 0.0
        self._window = None
        self._band = None

    @property
    def speaking(self) -> bool:
        return self._speaking

    def false_alarm(self) -> None:
        """A barge-in that ended almost at once was probably IRA's own echo: trust echo more."""
        self.coupling = min(3.0, self.coupling * 1.6)

    def speech_seconds(self, event: "VadEvent") -> float:
        """How long the user actually spoke. An ended event's duration also counts
        the hangover silence, so it was never short enough to look like echo."""
        return max(0.0, event.duration - (self.hangover_s if event.ended else 0.0))

    def _voice_band_ratio(self, samples: np.ndarray) -> float:
        if self._window is None or self._window.size != samples.size:
            self._window = np.hanning(samples.size).astype(np.float32)
            freqs = np.fft.rfftfreq(samples.size, 1.0 / self.sample_rate)
            self._band = (freqs >= 90.0) & (freqs <= 4000.0)
        spectrum = np.abs(np.fft.rfft(samples * self._window)) ** 2
        total = float(spectrum.sum()) + 1e-9
        return float(spectrum[self._band].sum()) / total

    def process(self, frame: bytes, echo_ref: float = 0.0) -> VadEvent:
        """Classify one frame. echo_ref: IRA's recent output loudness, RMS in int16 units."""
        samples = np.frombuffer(frame, dtype=np.int16).astype(np.float32)
        if samples.size == 0:
            return VadEvent(speaking=self._speaking)
        frame_s = samples.size / self.sample_rate
        rms = float(np.sqrt(np.mean(samples ** 2)))

        echo = self.coupling * echo_ref
        threshold = max(self.min_rms, self.noise_floor * self.snr)
        if echo_ref > 0.0:
            threshold = max(threshold, self.noise_floor + echo * self.echo_margin)
        voiced = rms > threshold and self._voice_band_ratio(samples) >= self.voice_ratio

        if not voiced:
            if echo_ref > 50.0:
                # Learn how much of IRA the mic picks up: quick to trust a
                # lower coupling, slow to accept a higher one.
                observed = max(0.0, rms - self.noise_floor) / echo_ref
                alpha = 0.3 if observed < self.coupling else 0.05
                self.coupling = min(3.0, max(0.02, self.coupling + alpha * (observed - self.coupling)))
            else:
                # Learn the room: drop fast toward quiet, rise slowly toward
                # louder, so a burst of speech barely moves the floor.
                alpha = 0.2 if rms < self.noise_floor else 0.02
                self.noise_floor = max(40.0, self.noise_floor + alpha * (rms - self.noise_floor))

        event = VadEvent()
        if voiced:
            self._voiced_s += frame_s
            self._silent_s = 0.0
            if not self._speaking and self._voiced_s >= self.onset_s:
                self._speaking = True
                self._started_at = time.monotonic() - self._voiced_s
                event.started = True
        else:
            self._silent_s += frame_s
            if not self._speaking:
                self._voiced_s = 0.0
            elif self._silent_s >= self.hangover_s:
                self._speaking = False
                self._voiced_s = 0.0
                event.ended = True

        event.speaking = self._speaking
        if self._speaking or event.ended:
            event.duration = time.monotonic() - self._started_at
        return event
