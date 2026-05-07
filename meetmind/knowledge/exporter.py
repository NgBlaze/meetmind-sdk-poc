"""Markdown / JSON export of session notes."""

from __future__ import annotations

import json
from datetime import datetime

from meetmind.state.repo import StateRepository


def export_md(state: StateRepository, session_id: str) -> str:
    notes = state.list_notes(session_id)
    session = state.get_session(session_id)
    title = f"Session {session_id}"

    lines = [f"# {title}", ""]
    if session is not None:
        if session["started_at"]:
            lines.append(f"_started: {session['started_at']}_")
        if session["ended_at"]:
            lines.append(f"_ended: {session['ended_at']}_")
        lines.append("")

    for kind, heading in (
        ("decision", "Decisions"),
        ("action", "Action Items"),
        ("key_point", "Key Points"),
    ):
        items = [n for n in notes if n["kind"] == kind]
        if not items:
            continue
        lines.append(f"## {heading}")
        for n in items:
            lines.append(f"- {n['text']}")
        lines.append("")

    if not notes:
        lines.append("_No notes captured._")
    return "\n".join(lines).rstrip() + "\n"


def export_json(state: StateRepository, session_id: str) -> str:
    notes = state.list_notes(session_id)
    session = state.get_session(session_id)
    payload = {
        "session_id": session_id,
        "started_at": _iso(session["started_at"]) if session else None,
        "ended_at": _iso(session["ended_at"]) if session else None,
        "notes": [
            {
                "kind": n["kind"],
                "text": n["text"],
                "speaker": n["speaker"],
                "captured_at": _iso(n["captured_at"]),
            }
            for n in notes
        ],
    }
    return json.dumps(payload, indent=2)


def _iso(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)
