"""OpenWakeWord trigger — fires `on_wake` when the wake word is detected."""

from __future__ import annotations

from typing import Callable

from meetmind.config import Settings
from meetmind.logging_setup import get_logger


class OpenWakeWordTrigger:
    def __init__(
        self,
        settings: Settings,
        on_wake: Callable[[], None],
    ):
        self.settings = settings
        self.on_wake = on_wake
        self.threshold = settings.wake_threshold
        self.cooldown_s = settings.wake_cooldown_s
        self.log = get_logger("meetmind.wake")
        self._model = None
        self._buf = None
        self._np = None
        self._last_fire = 0.0

    def _ensure_model(self):
        if self._model is not None:
            return
        from openwakeword.model import Model  # type: ignore
        import numpy as np

        self._np = np
        self._buf = np.zeros((0,), dtype="int16")
        # tflite-runtime has no Python 3.13 wheels; force onnx so the model loads
        # against onnxruntime (already pulled in by chromadb).
        self._model = Model(
            wakeword_models=[self.settings.wake_word],
            inference_framework="onnx",
        )
        self.log.info("openwakeword loaded: %s", self.settings.wake_word)

    def feed(self, frame) -> None:
        try:
            self._ensure_model()
        except Exception:
            self.log.exception("wake word model load failed; disabling")
            return
        # openwakeword expects int16 chunks of 1280 samples (80ms @ 16k)
        import time as _time

        chunk = (frame * 32767).astype(self._np.int16)
        self._buf = self._np.concatenate([self._buf, chunk])
        while len(self._buf) >= 1280:
            window = self._buf[:1280]
            self._buf = self._buf[1280:]
            preds = self._model.predict(window)
            score = max(preds.values()) if preds else 0.0
            if score >= self.threshold:
                now = _time.monotonic()
                if now - self._last_fire > self.cooldown_s:
                    self._last_fire = now
                    self.on_wake()
