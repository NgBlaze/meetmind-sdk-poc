from __future__ import annotations

from pathlib import Path

from meetmind import MeetMindSDK, Settings


def test_sdk_init_creates_db_and_dirs(tmp_path: Path):
    s = Settings(
        data_dir=tmp_path,
        chroma_path=tmp_path / "chroma",
        sqlite_path=tmp_path / "meetmind.sqlite",
    )
    sdk = MeetMindSDK(s)
    assert (tmp_path / "meetmind.sqlite").exists()
    assert (tmp_path / "chroma").exists()

    sid = sdk.start_session()
    assert sdk.state.get_session(sid) is not None

    summary = sdk.end_session(sid)
    assert summary.session_id == sid
    assert summary.message_count == 0
