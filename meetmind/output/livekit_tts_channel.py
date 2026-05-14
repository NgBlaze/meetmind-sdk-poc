"""LiveKit TTS channel — publishes reply audio into the LiveKit room."""

from __future__ import annotations

import asyncio
import concurrent.futures
from typing import Any

from meetmind.logging_setup import get_logger
from meetmind.types import Reply

# Dedicated thread pool for TTS so we don't deadlock the main event loop
_tts_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="lk-tts")


class LiveKitTTSChannel:
    """OutputDispatcher channel that synthesises TTS and publishes
    audio frames into the LiveKit room via the connector's AudioSource."""

    def __init__(self, connector: Any):
        self._connector = connector
        self.log = get_logger("meetmind.livekit_tts_channel")
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Set the event loop reference (called from connector's _arun)."""
        self._loop = loop

    def send(self, reply: Reply) -> None:
        if self._loop is None or self._loop.is_closed():
            self.log.warning("no event loop available for TTS (loop=%s)", self._loop)
            return

        # Drop this reply if TTS is already playing audio
        if self._connector._tts_playing:
            self.log.info("dropping TTS reply (already playing)")
            return

        try:
            self.log.info("scheduling TTS for reply (%d chars)", len(reply.text))
            asyncio.run_coroutine_threadsafe(
                self._connector._publish_tts_reply(reply.text),
                self._loop,
            )
            reply.spoken = True
        except Exception:
            self.log.exception("LiveKit TTS scheduling failed")
