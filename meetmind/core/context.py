"""ContextListener — rolling per-session window of recent Messages."""

from __future__ import annotations

from collections import deque
from typing import Iterable

from meetmind.types import Message


class ContextListener:
    def __init__(self, window: int = 30):
        self.window = window
        self._buffers: dict[str, deque[Message]] = {}

    def _buf(self, session_id: str) -> deque[Message]:
        if session_id not in self._buffers:
            self._buffers[session_id] = deque(maxlen=self.window)
        return self._buffers[session_id]

    def add(self, msg: Message) -> None:
        self._buf(msg.session_id).append(msg)

    def hydrate(self, session_id: str, messages: Iterable[Message]) -> None:
        """Rebuild the window from persisted history (e.g. on session resume)."""
        buf = self._buf(session_id)
        buf.clear()
        for m in list(messages)[-self.window :]:
            buf.append(m)

    def snapshot(self, session_id: str) -> list[Message]:
        return list(self._buf(session_id))

    def clear(self, session_id: str) -> None:
        self._buffers.pop(session_id, None)

    def format_for_prompt(self, session_id: str, max_chars: int = 2000) -> str:
        lines = [f"{m.speaker}: {m.text}" for m in self.snapshot(session_id)]
        out = "\n".join(lines)
        if len(out) > max_chars:
            out = out[-max_chars:]
        return out
