"""Recall TTS channel — sends TTS replies back into the meeting via Recall
Output Media API."""

from __future__ import annotations

import asyncio
from typing import Any

from meetmind.logging_setup import get_logger
from meetmind.types import Reply


class RecallTTSChannel:
    """OutputDispatcher channel that synthesises TTS via Piper, encodes to
    MP3, and sends to the meeting through the Recall Output Media API."""

    def __init__(self, connector: Any):
        self._connector = connector
        self.log = get_logger("meetmind.recall_tts_channel")
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def send(self, reply: Reply) -> None:
        if self._loop is None or self._loop.is_closed():
            self.log.warning("no event loop for TTS")
            return

        if self._connector._busy:
            self.log.info("dropping TTS reply (busy)")
            return

        try:
            self.log.info("scheduling TTS for reply (%d chars)", len(reply.text))
            asyncio.run_coroutine_threadsafe(
                self._connector.publish_tts_reply(reply.text),
                self._loop,
            )
            reply.spoken = True
        except Exception:
            self.log.exception("Recall TTS scheduling failed")
