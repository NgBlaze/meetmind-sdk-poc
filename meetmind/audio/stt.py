"""Faster-Whisper STT — buffers audio frames into windows, emits transcript text.

Window flush triggers:
  - buffer reaches `max_window_s` seconds
  - external `flush()` call (e.g. on VAD silence boundary)
"""

from __future__ import annotations

from typing import Callable

from meetmind.config import Settings
from meetmind.logging_setup import get_logger

SAMPLE_RATE = 16000


class FasterWhisperSTT:
    def __init__(
        self,
        settings: Settings,
        on_transcript: Callable[[str], None],
    ):
        self.settings = settings
        self.on_transcript = on_transcript
        sr = settings.audio_sample_rate
        self.max_samples = int(settings.stt_window_max_s * sr)
        self.min_samples = int(settings.stt_window_min_s * sr)
        self.log = get_logger("meetmind.stt")
        self._model = None
        self._buf = None  # numpy array, lazy
        self._np = None

    def _ensure_model(self):
        if self._model is not None:
            return
        from faster_whisper import WhisperModel  # type: ignore
        import numpy as np

        self._np = np
        self._buf = np.zeros((0,), dtype="float32")
        self.log.info("loading faster-whisper model=%s compute=%s",
                      self.settings.stt_model, self.settings.stt_compute_type)
        self._model = WhisperModel(
            self.settings.stt_model,
            device=self.settings.stt_device,
            compute_type=self.settings.stt_compute_type,
        )

    def feed(self, frame) -> None:
        self._ensure_model()
        self._buf = self._np.concatenate([self._buf, frame])
        if len(self._buf) >= self.max_samples:
            self.flush()

    def flush(self, force: bool = False) -> None:
        if self._buf is None or len(self._buf) == 0:
            return
        if not force and len(self._buf) < self.min_samples:
            return
        audio = self._buf
        self._buf = self._np.zeros((0,), dtype="float32")
        try:
            segments, _info = self._model.transcribe(
                audio,
                language=self.settings.stt_language,
                vad_filter=self.settings.stt_vad_filter,
                beam_size=self.settings.stt_beam_size,
            )
            text = " ".join(s.text.strip() for s in segments).strip()
        except Exception:
            self.log.exception("STT transcription failed")
            return
        if text:
            self.on_transcript(text)
