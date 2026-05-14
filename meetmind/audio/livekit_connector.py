"""LiveKitConnector — joins a LiveKit room as a bot participant, receives
audio from other participants, feeds transcripts to the MeetMind SDK, and
publishes TTS replies back as an audio track.

Replaces LocalConnector for real multi-user meeting scenarios.
"""

from __future__ import annotations

import asyncio
from typing import Any

from meetmind.logging_setup import get_logger
from meetmind.types import Message


class LiveKitConnector:
    """Connector that bridges a LiveKit room to the MeetMind SDK pipeline.

    Audio flow:
        participant audio track → PCM frames → STT → SDK.ingest_sync()
        SDK reply → TTS → published audio track back to room
    """

    def __init__(
        self,
        *,
        room_name: str | None = None,
        participant_identity: str = "meetmind-agent",
        enable_vad: bool = True,
        enable_wake: bool = True,
        auto_trigger_s: float = 10.0,
    ):
        self.room_name = room_name
        self.participant_identity = participant_identity
        self.enable_vad = enable_vad
        self.enable_wake = enable_wake
        self.auto_trigger_s = auto_trigger_s
        self.log = get_logger("meetmind.livekit")
        self._sdk: Any = None
        self._session_id: str | None = None
        self._stt = None
        self._vad = None
        self._wake = None
        self._tts = None
        self._busy = False          # re-entry guard for wake/silence handlers
        self._tts_playing = False   # True while TTS audio is being published
        self._room = None
        self._audio_source = None
        self._speech_start: float | None = None  # monotonic time of first transcript in current speech burst
        self._last_auto_trigger: float = 0.0
        self._tts_lock: asyncio.Lock | None = None  # serializes TTS publishing

    def _on_transcript(self, text: str) -> None:
        if not self._sdk or not self._session_id:
            return
        import time as _time

        now = _time.monotonic()

        # Track continuous speech for auto-trigger
        if self._speech_start is None:
            self._speech_start = now

        msg = Message(session_id=self._session_id, speaker="user", text=text)
        # Run the synchronous SDK ingest in a thread so it doesn't block the event loop.
        # This allows TTS coroutines (scheduled via run_coroutine_threadsafe) to execute.
        try:
            loop = asyncio.get_running_loop()
            loop.run_in_executor(None, self._sdk.ingest_sync, msg)
        except RuntimeError:
            self._sdk.ingest_sync(msg)

        # Auto-trigger: if speech has been going for auto_trigger_s without a
        # wake word, fire the wake-word pipeline as a fallback.
        elapsed = now - self._speech_start
        if (
            self.auto_trigger_s > 0
            and elapsed >= self.auto_trigger_s
            and not self._busy
            and now - self._last_auto_trigger > self.auto_trigger_s
        ):
            self._last_auto_trigger = now
            self._speech_start = now  # reset for next burst
            self.log.info("auto-trigger after %.1fs of speech (no wake word)", elapsed)
            self._on_wake()

    def _on_silence(self, duration_s: float) -> None:
        if not self._sdk or not self._session_id:
            return
        self._speech_start = None  # reset auto-trigger timer on silence
        if self._busy:
            return
        if self._stt is not None:
            self._stt.flush(force=True)
        asyncio.ensure_future(self._handle_silence(duration_s))

    async def _handle_silence(self, duration_s: float) -> None:
        self._busy = True
        try:
            await self._sdk.on_silence(self._session_id, duration_s)
            await asyncio.sleep(1.5)
        finally:
            self._busy = False

    def _on_wake(self) -> None:
        if not self._sdk or not self._session_id:
            return
        self._speech_start = None  # reset auto-trigger timer
        if self._busy:
            return
        if self._stt is not None:
            self._stt.flush(force=True)
        self._busy = True
        asyncio.ensure_future(self._handle_wake())

    async def _handle_wake(self) -> None:
        try:
            await self._sdk.on_wake_word(self._session_id)
            await asyncio.sleep(2.0)
        finally:
            self._busy = False

    async def _process_audio_stream(self, stream) -> None:
        """Consume an audio stream from a LiveKit participant track."""
        async for frame_event in stream:
            frame = frame_event.frame
            # LiveKit AudioFrame: data is int16 PCM; convert to float32 for our pipeline
            import numpy as np

            pcm_int16 = np.frombuffer(frame.data, dtype=np.int16)
            pcm_float = pcm_int16.astype(np.float32) / 32768.0

            # Skip all processing while TTS is playing to avoid
            # transcribing our own output and piling up replies
            if self._tts_playing:
                continue

            if self._stt is not None:
                self._stt.feed(pcm_float)
            if self._vad is not None:
                self._vad.feed(pcm_float)
            if self._wake is not None:
                self._wake.feed(pcm_float)

    def _on_track_subscribed(self, track, publication, participant) -> None:
        """Called when a remote participant's audio track is subscribed."""
        from livekit.rtc import AudioStream, TrackKind

        if track.kind != TrackKind.KIND_AUDIO:
            return

        self.log.info(
            "subscribed to audio from %s (%s)",
            participant.identity,
            track.sid,
        )
        stream = AudioStream(track, sample_rate=16000, num_channels=1)
        asyncio.ensure_future(self._process_audio_stream(stream))

    async def _publish_tts_reply(self, text: str) -> None:
        """Synthesise text via Piper and publish as an audio track to the room."""
        if self._audio_source is None or self._room is None:
            return

        # Serialize TTS: only one reply at a time to avoid AudioSource collisions
        if self._tts_lock is None:
            self._tts_lock = asyncio.Lock()

        async with self._tts_lock:
            from livekit.rtc import AudioFrame

            # Suppress STT while speaking so we don't transcribe our own output
            self._tts_playing = True
            try:
                import numpy as np

                # Run CPU-heavy Piper synthesis in a thread so we don't block the event loop
                loop = asyncio.get_running_loop()
                audio_int16 = await loop.run_in_executor(None, self._synthesize_tts, text)
                if audio_int16 is None:
                    return

                # Send in 20ms frames (320 samples at 16kHz)
                target_rate = 16000
                frame_size = 320
                for i in range(0, len(audio_int16), frame_size):
                    frame_data = audio_int16[i : i + frame_size]
                    if len(frame_data) < frame_size:
                        frame_data = np.pad(frame_data, (0, frame_size - len(frame_data)))
                    audio_frame = AudioFrame(
                        data=frame_data.tobytes(),
                        sample_rate=target_rate,
                        num_channels=1,
                        samples_per_channel=frame_size,
                    )
                    await self._audio_source.capture_frame(audio_frame)

                self.log.info("TTS reply published (%d frames)", len(audio_int16) // frame_size)

                # Brief cooldown after speaking so we don't immediately re-trigger
                await asyncio.sleep(1.0)

            except Exception:
                self.log.exception("failed to publish TTS reply to room")
            finally:
                self._tts_playing = False
                self._speech_start = None  # reset auto-trigger timer after speaking

    def _synthesize_tts(self, text: str):
        """Synchronous Piper TTS synthesis — runs in a thread pool."""
        import numpy as np
        from meetmind.audio.tts import PiperTTS

        tts = PiperTTS(self._sdk.settings, voice_path=self._sdk.settings.tts_voice_path or None)
        tts._ensure_voice()

        chunks = []
        for chunk in tts._voice.synthesize(text):
            chunks.append(chunk.audio_float_array)
        if not chunks:
            return None
        audio = np.concatenate(chunks)

        # Resample from Piper's native rate to 16kHz (AudioSource rate)
        piper_rate = tts._voice.config.sample_rate
        target_rate = 16000
        if piper_rate != target_rate:
            duration = len(audio) / piper_rate
            target_len = int(duration * target_rate)
            indices = np.linspace(0, len(audio) - 1, target_len)
            audio = np.interp(indices, np.arange(len(audio)), audio)

        return (audio * 32767).astype(np.int16)

    async def _arun(self) -> None:
        from livekit.rtc import AudioSource, LocalAudioTrack, Room, RoomOptions

        s = self._sdk.settings

        # Initialize STT
        from meetmind.audio.stt import FasterWhisperSTT

        self._stt = FasterWhisperSTT(s, self._on_transcript)

        # Initialize VAD / Wake word (same as LocalConnector)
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

        # Connect to the LiveKit room
        self._room = Room()
        self._room.on("track_subscribed", self._on_track_subscribed)

        url = s.livekit_url
        # Generate an access token for the bot
        from livekit.api import AccessToken, VideoGrants

        token = (
            AccessToken(s.livekit_api_key, s.livekit_api_secret)
            .with_identity(self.participant_identity)
            .with_name("MeetMind Agent")
            .with_grants(
                VideoGrants(
                    room_join=True,
                    room=self.room_name or "",
                )
            )
            .to_jwt()
        )

        self.log.info(
            "connecting to LiveKit room=%s url=%s identity=%s",
            self.room_name,
            url,
            self.participant_identity,
        )
        await self._room.connect(url, token, options=RoomOptions())
        self.log.info("connected to LiveKit room: %s", self._room.name)

        # Publish an audio track so we can send TTS replies
        from livekit.rtc import TrackPublishOptions

        self._audio_source = AudioSource(sample_rate=16000, num_channels=1)
        audio_track = LocalAudioTrack.create_audio_track("meetmind-tts", self._audio_source)
        await self._room.local_participant.publish_track(
            audio_track,
            TrackPublishOptions(dtx=False, red=False),
        )
        # Explicitly unmute the track so the server tells all clients it's active
        audio_track.unmute()
        self.log.info("published TTS audio track to room (unmuted)")

        # Send a short burst of silence so LiveKit doesn't mark the track as muted
        import numpy as np
        from livekit.rtc import AudioFrame
        silence = np.zeros(320, dtype=np.int16)
        for _ in range(50):  # ~1 second of silence (50 × 20ms frames)
            frame = AudioFrame(
                data=silence.tobytes(),
                sample_rate=16000,
                num_channels=1,
                samples_per_channel=320,
            )
            await self._audio_source.capture_frame(frame)

        # Give the TTS channel a reference to this event loop so it can schedule coroutines
        for ch in self._sdk.output.channels:
            if hasattr(ch, "set_loop"):
                ch.set_loop(asyncio.get_running_loop())

        # Keep running until disconnected or interrupted
        disconnect_event = asyncio.Event()

        @self._room.on("disconnected")
        def _on_disconnect(*args):
            self.log.info("disconnected from LiveKit room")
            disconnect_event.set()

        # Flush any remaining STT on disconnect
        await disconnect_event.wait()
        if self._stt is not None:
            self._stt.flush(force=True)

    def run(self, sdk, session_id: str | None = None) -> None:
        """Entry point — mirrors LocalConnector.run() interface."""
        self._sdk = sdk
        self._session_id = sdk.start_session(
            session_id or self.room_name,
            title=f"LiveKit: {self.room_name or 'auto'}",
        )
        try:
            asyncio.run(self._arun())
        except KeyboardInterrupt:
            self.log.info("interrupted; ending session")
        finally:
            sdk.end_session(self._session_id)
