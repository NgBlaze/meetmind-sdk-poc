from __future__ import annotations

from meetmind.logging_setup import get_logger
from meetmind.types import Reply


class OutputDispatcher:
    def __init__(self):
        self.channels: list = []
        self.log = get_logger("meetmind.output")

    def add_channel(self, channel) -> None:
        self.channels.append(channel)

    def dispatch(self, reply: Reply) -> None:
        for ch in self.channels:
            try:
                ch.send(reply)
            except Exception:
                self.log.exception("channel %s failed", type(ch).__name__)
