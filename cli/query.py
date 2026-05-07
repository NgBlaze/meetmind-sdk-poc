from __future__ import annotations

from meetmind import MeetMindSDK


def run(question: str, session_id: str | None = None) -> int:
    sdk = MeetMindSDK()
    result = sdk.query(question, session_id=session_id)
    print(f"\nQ: {result.question}\n")
    print(f"A:\n{result.answer}\n")
    return 0
