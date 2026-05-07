"""WebRTC VAD — emits a `silence` event after `threshold_s` of continuous silence.

Uses Google's WebRTC VAD via `webrtcvad-wheels`: tiny C extension, no ML deps.
Lower nuance than Silero, but more than enough for a silence-gate trigger.
"""

from __future__ import annotations

import time
from typing import Callable

from meetmind.logging_setup import get_logger

SAMPLE_RATE = 16000


class SileroVADTrigger:
    """Class name kept for connector wiring; underlying engine is WebRTC VAD."""

    def __init__(
        self,
        on_silence: Callable[[float], None],
        threshold_s: float = 5.0,
        speech_prob_threshold: float = 0.5,  # unused; kept for API compatibility
        sample_rate: int = SAMPLE_RATE,
        aggressiveness: int = 2,  # 0..3, higher = more aggressive at filtering non-speech
    ):
        self.on_silence = on_silence
        self.threshold_s = threshold_s
        self.sample_rate = sample_rate
        self.aggressiveness = aggressiveness
        self.log = get_logger("meetmind.vad")
        self._vad = None
        self._silence_started: float | None = None
        self._fired = False

    def _ensure(self):
        if self._vad is not None:
            return
        import webrtcvad  # type: ignore

        self._vad = webrtcvad.Vad(self.aggressiveness)

    def feed(self, frame) -> None:
        try:
            self._ensure()
        except Exception:
            self.log.exception("VAD load failed; disabling")
            return
        import numpy as np

        # WebRTC VAD wants 10/20/30ms frames at 8/16/32/48kHz, int16 PCM.
        sr = self.sample_rate
        valid_samples = {sr // 100, (sr * 2) // 100, (sr * 3) // 100}
        if len(frame) not in valid_samples:
            target = (sr * 3) // 100
            if len(frame) >= target:
                frame = frame[:target]
            else:
                padded = np.zeros(target, dtype="float32")
                padded[: len(frame)] = frame
                frame = padded

        pcm = (np.clip(frame, -1.0, 1.0) * 32767).astype(np.int16).tobytes()
        try:
            is_speech = self._vad.is_speech(pcm, sr)
        except Exception:
            self.log.exception("VAD frame failed")
            return

        now = time.monotonic()
        if is_speech:
            self._silence_started = None
            self._fired = False
            return
        if self._silence_started is None:
            self._silence_started = now
            return
        elapsed = now - self._silence_started
        if elapsed >= self.threshold_s and not self._fired:
            self._fired = True
            self.on_silence(elapsed)
