from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

TriggerType = Literal["message", "silence", "wake_word"]
RelevanceMode = Literal["reactive", "passive", "wake"]
NoteKind = Literal["decision", "action", "key_point"]


def _now() -> datetime:
    return datetime.utcnow()


def _uuid() -> str:
    return uuid4().hex


class Message(BaseModel):
    id: str = Field(default_factory=_uuid)
    session_id: str
    speaker: str = "user"
    text: str
    ts: datetime = Field(default_factory=_now)
    trigger_type: TriggerType = "message"


class RelevanceDecision(BaseModel):
    respond: bool
    score: float
    reason: str
    mode: RelevanceMode
    message_id: str | None = None
    decided_at: datetime = Field(default_factory=_now)


class Reply(BaseModel):
    id: str = Field(default_factory=_uuid)
    message_id: str
    text: str
    spoken: bool = False
    rag_chunks_used: list[dict[str, Any]] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=_now)


class Note(BaseModel):
    id: str = Field(default_factory=_uuid)
    session_id: str
    kind: NoteKind
    text: str
    speaker: str | None = None
    owner: str | None = None
    due: str | None = None
    captured_at: datetime = Field(default_factory=_now)


class SessionSummary(BaseModel):
    session_id: str
    title: str | None = None
    participants: list[str] = Field(default_factory=list)
    started_at: datetime
    ended_at: datetime | None
    message_count: int
    note_count: int
    notes: list[Note] = Field(default_factory=list)


class QueryResult(BaseModel):
    question: str
    answer: str
    source_notes: list[Note] = Field(default_factory=list)
