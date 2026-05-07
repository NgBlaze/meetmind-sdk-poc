from __future__ import annotations

import sys

from meetmind.types import Reply


class TextChannel:
    def __init__(self, stream=sys.stdout):
        self.stream = stream

    def send(self, reply: Reply) -> None:
        print(f"[meetmind] {reply.text}", file=self.stream, flush=True)
