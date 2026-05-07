"""NoteCapture — extract structured notes from a transcript window via LLM."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from meetmind.core.context import ContextListener
from meetmind.knowledge.store import KnowledgeDB
from meetmind.llm.client import GroqClient, LLMError
from meetmind.llm.prompts import NOTE_CAPTURE_SYSTEM, NOTE_CAPTURE_USER_TEMPLATE
from meetmind.logging_setup import get_logger
from meetmind.state.repo import StateRepository
from meetmind.types import Note


class _DecisionItem(BaseModel):
    text: str
    speaker: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _coerce(cls, v):
        return {"text": v} if isinstance(v, str) else v


class _ActionItem(BaseModel):
    text: str
    owner: str | None = None
    due: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _coerce(cls, v):
        return {"text": v} if isinstance(v, str) else v


class _KeyPoint(BaseModel):
    text: str

    @model_validator(mode="before")
    @classmethod
    def _coerce(cls, v):
        return {"text": v} if isinstance(v, str) else v


class _CaptureOut(BaseModel):
    decisions: list[_DecisionItem] = Field(default_factory=list)
    actions: list[_ActionItem] = Field(default_factory=list)
    key_points: list[_KeyPoint] = Field(default_factory=list)


class NoteCapture:
    def __init__(
        self,
        llm: GroqClient,
        knowledge: KnowledgeDB,
        state: StateRepository,
        context: ContextListener,
    ):
        self.llm = llm
        self.knowledge = knowledge
        self.state = state
        self.context = context
        self.log = get_logger("meetmind.notes")

    def capture(self, session_id: str) -> list[Note]:
        # `settings` lives on llm; pull via store for cleanliness.
        s = self.knowledge.settings
        transcript = self.context.format_for_prompt(
            session_id, max_chars=s.note_transcript_max_chars
        )
        if not transcript.strip():
            return []
        prompt = NOTE_CAPTURE_USER_TEMPLATE.format(transcript=transcript)
        try:
            out = self.llm.generate_json(
                NOTE_CAPTURE_SYSTEM, prompt, _CaptureOut,
                temperature=s.notes_temperature,
                max_tokens=s.notes_max_tokens,
            )
        except LLMError:
            self.log.exception("note capture failed")
            return []

        notes: list[Note] = []
        for d in out.decisions:
            notes.append(Note(session_id=session_id, kind="decision",
                              text=d.text, speaker=d.speaker))
        for a in out.actions:
            notes.append(Note(session_id=session_id, kind="action",
                              text=a.text, owner=a.owner, due=a.due))
        for k in out.key_points:
            notes.append(Note(session_id=session_id, kind="key_point", text=k.text))

        row = self.state.get_session(session_id)
        meeting_title = row["title"] if row else None

        new_notes: list[Note] = []
        for n in notes:
            chroma_id = self.knowledge.add_note(n, meeting_title=meeting_title)
            if self.state.add_note_index(chroma_id, n):
                new_notes.append(n)

        self.log.info(
            "captured %d notes (%d new) for session %s",
            len(notes), len(new_notes), session_id,
        )
        return new_notes
