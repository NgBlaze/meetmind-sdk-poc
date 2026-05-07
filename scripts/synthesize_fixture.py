"""Synthesize a fixture's messages to a single WAV via Piper, for audio testing.

Usage:
    uv run python scripts/synthesize_fixture.py fixtures/sprint_planning.json \
        --voice data/piper/en_US-lessac-low.onnx \
        --out fixtures/sprint_planning.wav
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from piper.voice import PiperVoice


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("fixture")
    ap.add_argument("--voice", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--gap-ms", type=int, default=300, help="silence between turns")
    args = ap.parse_args()

    voice = PiperVoice.load(args.voice)
    sr = voice.config.sample_rate
    silence = np.zeros(int(sr * args.gap_ms / 1000), dtype=np.int16)

    data = json.loads(Path(args.fixture).read_text())
    chunks: list[np.ndarray] = []
    for entry in data.get("messages", []):
        text = entry["text"]
        # Optional: prefix with speaker so the audio sounds like a real meeting
        line = f"{entry.get('speaker', 'speaker')}: {text}"
        for ac in voice.synthesize(line):
            chunks.append(ac.audio_int16_array)
        chunks.append(silence)

    if not chunks:
        print("no messages in fixture", file=sys.stderr)
        return 1

    out = np.concatenate(chunks)
    sf.write(args.out, out, sr)
    print(f"wrote {args.out} ({len(out) / sr:.1f}s @ {sr}Hz)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
