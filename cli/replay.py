"""Replay a fixture through the SDK.

JSON fixture: text-only path (M6) — reads messages list, ingests directly.
WAV fixture:  audio path (M7+) — drives the LocalConnector with FileReplaySource.
"""

from __future__ import annotations

import json
from pathlib import Path

from meetmind import MeetMindSDK
from meetmind.types import Message


def run(path: str, session_id: str | None = None) -> int:
    p = Path(path)
    if not p.exists():
        print(f"fixture not found: {path}")
        return 2
    if p.suffix.lower() == ".json":
        return _replay_json(p, session_id)
    if p.suffix.lower() in (".wav", ".flac", ".mp3", ".m4a"):
        return _replay_audio(p, session_id)
    print(f"unsupported fixture type: {p.suffix}")
    return 2


def _replay_json(path: Path, session_id: str | None) -> int:
    data = json.loads(path.read_text())
    sid = session_id or data.get("session_id") or path.stem
    sdk = MeetMindSDK()
    sdk.start_session(sid)

    title = data.get("title") or path.stem
    print(f"\n=== {title} (session={sid}) ===\n")

    for entry in data.get("messages", []):
        text = entry["text"]
        speaker = entry.get("speaker", "user")
        print(f"{speaker}: {text}")
        msg = Message(session_id=sid, speaker=speaker, text=text)
        decision = sdk.ingest_sync(msg)
        marker = "→ RESPOND" if decision.respond else "→ silent"
        print(f"  {marker} (score={decision.score:.2f}, {decision.reason})")

    summary = sdk.end_session(sid)
    print(
        f"\n--- session ended: {summary.message_count} messages, "
        f"{summary.note_count} notes captured ---"
    )
    return 0


def _replay_audio(path: Path, session_id: str | None) -> int:
    from meetmind.audio.connector import LocalConnector

    sdk = MeetMindSDK()
    sid = session_id or path.stem
    connector = LocalConnector.from_wav(str(path), realtime=False)
    sdk.attach_connector(connector)
    connector.run(sdk, session_id=sid)
    return 0
