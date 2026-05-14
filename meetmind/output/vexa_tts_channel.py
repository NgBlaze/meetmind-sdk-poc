"""Vexa TTS channel — sends reply text to Vexa's speak endpoint.

Unlike the Recall/LiveKit TTS channels, no local synthesis is needed.
Vexa's built-in Piper TTS service handles text→speech inside the bot.
"""

from __future__ import annotations

import asyncio
from typing import Any

from meetmind.logging_setup import get_logger
from meetmind.types import Reply


class VexaTTSChannel:
    """OutputDispatcher channel that makes the Vexa bot speak in the meeting."""

    def __init__(self, connector: Any):
        self._connector = connector
        self.log = get_logger("meetmind.vexa_tts_channel")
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
            self.log.info("scheduling speak for reply (%d chars)", len(reply.text))
            asyncio.run_coroutine_threadsafe(
                self._connector.publish_tts_reply(reply.text),
                self._loop,
            )
            reply.spoken = True
        except Exception:
            self.log.exception("Vexa TTS scheduling failed")
