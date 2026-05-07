"""LocalConnector — wires an audio source to STT + VAD + wake-word triggers,
then drives the SDK. Stand-in for Zoom RTMS / Meet Media API.
"""

from __future__ import annotations

import asyncio
from typing import Any

from meetmind.audio.source import FileReplaySource, MicSource, MultiMicSource
from meetmind.audio.stt import FasterWhisperSTT
from meetmind.logging_setup import get_logger
from meetmind.types import Message


class LocalConnector:
    def __init__(
        self,
        source: Any,
        *,
        enable_vad: bool = True,
        enable_wake: bool = True,
    ):
        self.source = source
        self.enable_vad = enable_vad
        self.enable_wake = enable_wake
        self.log = get_logger("meetmind.connector")
        self._sdk = None
        self._session_id: str | None = None
        self._stt: FasterWhisperSTT | None = None
        self._vad = None
        self._wake = None
        self._tts = None
        self._busy = False  # True while generating a response + playing TTS

    @classmethod
    def from_mic(cls, device: int | str | None = None, **kwargs) -> "LocalConnector":
        return cls(MicSource(device=device), **kwargs)

    @classmethod
    def from_multi_mic(cls, devices: list[int | str | None], **kwargs) -> "LocalConnector":
        """Capture from multiple microphones simultaneously (frames are mixed)."""
        return cls(MultiMicSource(devices), **kwargs)

    @classmethod
    def from_wav(cls, path: str, realtime: bool = True, **kwargs) -> "LocalConnector":
        return cls(FileReplaySource(path, realtime=realtime), **kwargs)

    # SDK-side handlers (wired in run())
    def _on_transcript(self, text: str) -> None:
        if not self._sdk or not self._session_id:
            return
        msg = Message(session_id=self._session_id, speaker="user", text=text)
        self._sdk.ingest_sync(msg)

    def _on_silence(self, duration_s: float) -> None:
        if not self._sdk or not self._session_id:
            return
        if self._busy:
            return
        if self._stt is not None:
            self._stt.flush(force=True)
        asyncio.create_task(self._handle_silence(duration_s))

    async def _handle_silence(self, duration_s: float) -> None:
        self._busy = True
        try:
            await self._sdk.on_silence(self._session_id, duration_s)
            if self._tts is not None:
                while self._tts.speaking:
                    await asyncio.sleep(0.05)
            await asyncio.sleep(1.5)
        finally:
            self._busy = False

    def _on_wake(self) -> None:
        if not self._sdk or not self._session_id:
            return
        if self._busy:
            return
        if self._stt is not None:
            self._stt.flush(force=True)
        self._busy = True
        asyncio.create_task(self._handle_wake())

    async def _handle_wake(self) -> None:
        try:
            await self._sdk.on_wake_word(self._session_id)
            if self._tts is not None:
                while self._tts.speaking:
                    await asyncio.sleep(0.05)
            await asyncio.sleep(2.0)  # suppress re-trigger after TTS ends
        finally:
            self._busy = False

    async def _arun(self) -> None:
        self._stt = FasterWhisperSTT(self._sdk.settings, self._on_transcript)

        s = self._sdk.settings
        if self.enable_vad and s.vad_enabled:
            from meetmind.audio.vad import SileroVADTrigger
            self._vad = SileroVADTrigger(
                self._on_silence,
                threshold_s=s.silence_threshold_s,
                speech_prob_threshold=s.vad_speech_prob_threshold,
                sample_rate=s.audio_sample_rate,
            )
        if self.enable_wake and s.wake_enabled:
            from meetmind.audio.wake import OpenWakeWordTrigger
            self._wake = OpenWakeWordTrigger(s, self._on_wake)

        async for frame in self.source.frames():
            self._stt.feed(frame)
            if self._vad is not None:
                self._vad.feed(frame)
            if self._wake is not None and not self._busy:
                self._wake.feed(frame)
        # source ended (file replay) — flush remaining audio
        if self._stt is not None:
            self._stt.flush(force=True)

    def run(self, sdk, session_id: str | None = None) -> None:
        self._sdk = sdk
        # Always go through start_session so the SQLite row exists even when
        # the caller supplies the session_id.
        self._session_id = sdk.start_session(session_id)
        try:
            asyncio.run(self._arun())
        except KeyboardInterrupt:
            self.log.info("interrupted; ending session")
        finally:
            sdk.end_session(self._session_id)
