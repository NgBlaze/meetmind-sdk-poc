from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from typing import Any

from meetmind.types import Message, Note, RelevanceDecision, Reply


class StateRepository:
    """Thin SQLite repo for sessions, messages, decisions, replies, notes index."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self._lock = threading.Lock()

    # --- sessions
    def create_session(
        self,
        session_id: str,
        title: str | None = None,
        participants: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            self.conn.execute(
                """INSERT OR IGNORE INTO sessions
                   (id, started_at, title, participants, metadata)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    session_id,
                    datetime.utcnow(),
                    title,
                    json.dumps(participants or []),
                    json.dumps(metadata or {}),
                ),
            )
            self.conn.commit()

    def end_session(self, session_id: str) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE sessions SET ended_at = ? WHERE id = ? AND ended_at IS NULL",
                (datetime.utcnow(), session_id),
            )
            self.conn.commit()

    def get_session(self, session_id: str) -> sqlite3.Row | None:
        with self._lock:
            cur = self.conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
            return cur.fetchone()

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute(
                "SELECT * FROM sessions ORDER BY started_at DESC"
            )
            return [dict(r) for r in cur.fetchall()]

    def find_session_by_title(self, title: str) -> sqlite3.Row | None:
        """Case-insensitive exact match; returns the most recent if duplicates exist."""
        with self._lock:
            cur = self.conn.execute(
                "SELECT * FROM sessions WHERE LOWER(title) = LOWER(?) ORDER BY started_at DESC LIMIT 1",
                (title,),
            )
            return cur.fetchone()

    # --- messages
    def add_message(self, msg: Message) -> None:
        with self._lock:
            self.conn.execute(
                """INSERT INTO messages (id, session_id, speaker, text, ts, trigger_type)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (msg.id, msg.session_id, msg.speaker, msg.text, msg.ts, msg.trigger_type),
            )
            self.conn.commit()

    def recent_messages(self, session_id: str, limit: int = 50) -> list[Message]:
        with self._lock:
            cur = self.conn.execute(
                """SELECT id, session_id, speaker, text, ts, trigger_type
                   FROM messages WHERE session_id = ?
                   ORDER BY ts DESC LIMIT ?""",
                (session_id, limit),
            )
            rows = list(cur.fetchall())
            rows.reverse()
            return [Message(**dict(r)) for r in rows]

    def count_messages(self, session_id: str) -> int:
        with self._lock:
            cur = self.conn.execute(
                "SELECT COUNT(*) FROM messages WHERE session_id = ?", (session_id,)
            )
            return int(cur.fetchone()[0])

    # --- decisions
    def log_decision(self, decision: RelevanceDecision) -> None:
        with self._lock:
            self.conn.execute(
                """INSERT INTO relevance_decisions
                   (message_id, respond, score, reason, mode, decided_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    decision.message_id,
                    int(decision.respond),
                    decision.score,
                    decision.reason,
                    decision.mode,
                    decision.decided_at,
                ),
            )
            self.conn.commit()

    # --- replies
    def add_reply(self, reply: Reply) -> None:
        with self._lock:
            self.conn.execute(
                """INSERT INTO replies (message_id, text, spoken, rag_chunks_used, generated_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    reply.message_id,
                    reply.text,
                    int(reply.spoken),
                    json.dumps(reply.rag_chunks_used),
                    reply.generated_at,
                ),
            )
            self.conn.commit()

    # --- notes index (mirror of Chroma `notes` collection)
    def add_note_index(self, chroma_id: str, note: Note) -> bool:
        """Returns True if the note was inserted; False if it was a duplicate."""
        with self._lock:
            cur = self.conn.execute(
                """INSERT OR IGNORE INTO notes_index
                   (chroma_id, session_id, kind, text, speaker, captured_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (chroma_id, note.session_id, note.kind, note.text, note.speaker, note.captured_at),
            )
            self.conn.commit()
            return cur.rowcount > 0

    def list_notes(self, session_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if session_id is None:
                cur = self.conn.execute(
                    "SELECT * FROM notes_index ORDER BY captured_at ASC"
                )
            else:
                cur = self.conn.execute(
                    "SELECT * FROM notes_index WHERE session_id = ? ORDER BY captured_at ASC",
                    (session_id,),
                )
            return [dict(r) for r in cur.fetchall()]

    def count_notes(self, session_id: str) -> int:
        with self._lock:
            cur = self.conn.execute(
                "SELECT COUNT(*) FROM notes_index WHERE session_id = ?", (session_id,)
            )
            return int(cur.fetchone()[0])
