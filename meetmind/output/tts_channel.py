from __future__ import annotations

from meetmind.logging_setup import get_logger
from meetmind.types import Reply


class TTSChannel:
    """OutputDispatcher channel that delegates to a Piper TTS instance."""

    def __init__(self, tts):
        self.tts = tts
        self.log = get_logger("meetmind.tts_channel")

    def send(self, reply: Reply) -> None:
        try:
            self.tts.speak(reply.text)
            reply.spoken = True
        except Exception:
            self.log.exception("TTS playback failed")
