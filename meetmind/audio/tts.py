"""Piper TTS — synthesize text to audio and play through the default output device."""

from __future__ import annotations

from pathlib import Path

from meetmind.config import Settings
from meetmind.logging_setup import get_logger


class PiperTTS:
    def __init__(self, settings: Settings, voice_path: str | Path | None = None):
        self.settings = settings
        self.log = get_logger("meetmind.tts")
        self.voice_path = Path(voice_path) if voice_path else None
        self._voice = None
        self.speaking = False

    def _ensure_voice(self):
        if self._voice is not None:
            return
        from piper.voice import PiperVoice  # type: ignore

        if not self.voice_path or not self.voice_path.exists():
            raise FileNotFoundError(
                f"Piper voice file not found at {self.voice_path}. "
                "Download a .onnx voice from https://huggingface.co/rhasspy/piper-voices "
                "(e.g. en_US-amy-medium.onnx + .json) and pass voice_path."
            )
        self._voice = PiperVoice.load(str(self.voice_path))

    def speak(self, text: str) -> None:
        self._ensure_voice()
        import time

        import numpy as np
        import sounddevice as sd

        chunks = []
        for chunk in self._voice.synthesize(text):
            chunks.append(chunk.audio_float_array)
        if not chunks:
            return
        audio = np.concatenate(chunks)
        self.speaking = True
        try:
            sd.play(audio, samplerate=self._voice.config.sample_rate)
            sd.wait()
            time.sleep(1.0)  # cooldown to avoid trailing echo triggers
        finally:
            self.speaking = False
