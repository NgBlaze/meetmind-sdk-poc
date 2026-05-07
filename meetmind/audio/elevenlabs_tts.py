"""ElevenLabs cloud TTS — higher quality alternative to Piper."""

from __future__ import annotations

from meetmind.config import Settings
from meetmind.logging_setup import get_logger


class ElevenLabsTTS:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.log = get_logger("meetmind.elevenlabs_tts")
        self._client = None
        self.speaking = False

    def _ensure_client(self):
        if self._client is not None:
            return
        from elevenlabs import ElevenLabs

        if not self.settings.elevenlabs_api_key:
            raise ValueError("ELEVENLABS_API_KEY is not set in .env")
        self._client = ElevenLabs(api_key=self.settings.elevenlabs_api_key)

    def speak(self, text: str) -> None:
        self._ensure_client()
        import io
        import time

        import numpy as np
        import sounddevice as sd
        import soundfile as sf

        # Default: "George" - warm, professional male voice
        # Other options: "cgSgspJ2msm6clMCkdW9" (Jessica), "EXAVITQu4vr4xnSDxMaL" (Sarah)
        voice_id = self.settings.elevenlabs_voice_id or "JBFqnCBsd6RMkjVDRZzb"

        self.speaking = True
        try:
            response = self._client.text_to_speech.convert(
                voice_id=voice_id,
                text=text,
                model_id="eleven_monolingual_v1",
                output_format="mp3_44100_128",
            )

            audio_bytes = b"".join(response)
            data, samplerate = sf.read(io.BytesIO(audio_bytes))
            if data.ndim > 1:
                data = data.mean(axis=1)
            data = data.astype(np.float32)

            sd.play(data, samplerate=samplerate)
            sd.wait()
            time.sleep(1.0)
        finally:
            self.speaking = False
