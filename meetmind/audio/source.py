"""Audio sources — yield 16kHz mono float32 frames.

All sources expose the same async-generator interface:
    async for frame in source.frames(): ...

where `frame` is a numpy.ndarray of shape (frame_samples,), dtype float32.
"""

from __future__ import annotations

import asyncio
import queue
from pathlib import Path
from typing import AsyncIterator

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000  # 480 samples @ 16 kHz


def list_devices() -> list[dict]:
    """Return all sounddevice input devices with id, name, and max_input_channels."""
    import sounddevice as sd

    return [
        {"id": i, "name": d["name"], "channels": d["max_input_channels"]}
        for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"] > 0
    ]


class MicSource:
    """Captures from a single input device (default if device=None)."""

    def __init__(
        self,
        sample_rate: int = SAMPLE_RATE,
        frame_samples: int = FRAME_SAMPLES,
        device: int | str | None = None,
    ):
        self.sample_rate = sample_rate
        self.frame_samples = frame_samples
        self.device = device
        self._q: queue.Queue = queue.Queue(maxsize=200)
        self._stream = None

    def _callback(self, indata, frames, time_info, status):  # noqa: ARG002
        try:
            self._q.put_nowait(indata.copy().reshape(-1))
        except queue.Full:
            pass  # drop on backpressure

    async def frames(self) -> AsyncIterator:
        import sounddevice as sd

        self._stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=1,
            dtype="float32",
            blocksize=self.frame_samples,
            device=self.device,
            callback=self._callback,
        )
        self._stream.start()
        try:
            loop = asyncio.get_running_loop()
            while True:
                frame = await loop.run_in_executor(None, self._q.get)
                yield frame
        finally:
            self._stream.stop()
            self._stream.close()


class MultiMicSource:
    """Captures from multiple input devices concurrently and mixes them.

    All device streams are averaged sample-by-sample into a single mono
    output. This lets you use multiple mics (e.g. a conference table setup
    or mic + system-audio loopback) without loading multiple Whisper models.

    Per-speaker attribution requires diarization (deferred to a later phase).
    """

    def __init__(
        self,
        devices: list[int | str | None],
        sample_rate: int = SAMPLE_RATE,
        frame_samples: int = FRAME_SAMPLES,
    ):
        if not devices:
            raise ValueError("MultiMicSource requires at least one device")
        self.devices = devices
        self.sample_rate = sample_rate
        self.frame_samples = frame_samples

    async def frames(self) -> AsyncIterator:
        import numpy as np
        import sounddevice as sd

        # One queue per device; frames arrive as float32 arrays.
        queues: list[asyncio.Queue] = [asyncio.Queue(maxsize=200) for _ in self.devices]
        loop = asyncio.get_running_loop()
        streams = []

        def _make_callback(q: asyncio.Queue):
            def _cb(indata, frames, time_info, status):  # noqa: ARG001
                frame = indata.copy().reshape(-1)
                try:
                    loop.call_soon_threadsafe(q.put_nowait, frame)
                except Exception:
                    pass
            return _cb

        for dev, q in zip(self.devices, queues):
            stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="float32",
                blocksize=self.frame_samples,
                device=dev,
                callback=_make_callback(q),
            )
            stream.start()
            streams.append(stream)

        try:
            while True:
                # Wait for all devices to produce a frame, then average them.
                frames_list = await asyncio.gather(*[q.get() for q in queues])
                mixed = np.mean(np.stack(frames_list, axis=0), axis=0).astype("float32")
                yield mixed
        finally:
            for s in streams:
                s.stop()
                s.close()


class FileReplaySource:
    """Reads a WAV at real-time pace, yielding the same frame shape as MicSource."""

    def __init__(
        self,
        path: str | Path,
        sample_rate: int = SAMPLE_RATE,
        frame_samples: int = FRAME_SAMPLES,
        realtime: bool = True,
    ):
        self.path = Path(path)
        self.sample_rate = sample_rate
        self.frame_samples = frame_samples
        self.realtime = realtime

    async def frames(self) -> AsyncIterator:
        import numpy as np
        import soundfile as sf

        data, sr = sf.read(str(self.path), dtype="float32", always_2d=False)
        if data.ndim == 2:
            data = data.mean(axis=1)
        if sr != self.sample_rate:
            ratio = self.sample_rate / sr
            new_n = int(len(data) * ratio)
            xp = np.linspace(0, 1, len(data), endpoint=False)
            x = np.linspace(0, 1, new_n, endpoint=False)
            data = np.interp(x, xp, data).astype("float32")

        n = self.frame_samples
        frame_period = self.frame_samples / self.sample_rate
        for i in range(0, len(data) - n + 1, n):
            frame = data[i : i + n]
            yield frame
            if self.realtime:
                await asyncio.sleep(frame_period)
