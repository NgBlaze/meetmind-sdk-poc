from __future__ import annotations

from meetmind import MeetMindSDK


def run(session_id: str, fmt: str = "md") -> int:
    sdk = MeetMindSDK()
    print(sdk.export(session_id, fmt=fmt))
    return 0
