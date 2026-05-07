"""MeetMindSDK — facade over Agent Core, Knowledge Layer, and connectors."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from meetmind.config import Settings
from meetmind.core.context import ContextListener
from meetmind.core.orchestrator import Orchestrator
from meetmind.core.relevance import RelevanceEngine
from meetmind.core.responder import ControlledResponse
from meetmind.knowledge.exporter import export_json, export_md
from meetmind.knowledge.note_capture import NoteCapture
from meetmind.knowledge.query_engine import QueryEngine
from meetmind.knowledge.store import KnowledgeDB
from meetmind.llm.client import GroqClient
from meetmind.logging_setup import get_logger, setup_logging
from meetmind.output.dispatcher import OutputDispatcher
from meetmind.output.text_channel import TextChannel
from meetmind.state.db import connect, init_schema
from meetmind.state.repo import StateRepository
from meetmind.types import (
    Message,
    QueryResult,
    RelevanceDecision,
    SessionSummary,
)


class MeetMindSDK:
    def __init__(self, config: Settings | None = None):
        self.settings = config or Settings.from_env()
        self.settings.ensure_dirs()
        setup_logging(
            self.settings.log_level,
            log_file=self.settings.log_file,
            log_format=self.settings.log_format,
        )
        self.log = get_logger("meetmind.sdk")

        # state
        self._conn = connect(
            self.settings.sqlite_path,
            busy_timeout_ms=self.settings.sqlite_busy_timeout_ms,
            wal=self.settings.sqlite_wal,
        )
        init_schema(self._conn)
        self.state = StateRepository(self._conn)

        # event subscribers
        self._handlers: dict[str, list[Any]] = {
            "transcript": [], "decision": [], "reply": [], "note": [],
        }

        # subsystems (lazy LLM-dependent ones built on first use)
        self.context = ContextListener(window=self.settings.context_window)
        self._llm: GroqClient | None = None
        self._knowledge: KnowledgeDB | None = None
        self._orchestrator: Orchestrator | None = None

        self._output = OutputDispatcher()
        self._output.add_channel(TextChannel())

        self._connector = None
        self.log.info(
            "MeetMindSDK ready (sqlite=%s chroma=%s)",
            self.settings.sqlite_path, self.settings.chroma_path,
        )

    # --- lazy subsystems
    def _ensure_orchestrator(self) -> Orchestrator:
        if self._orchestrator is not None:
            return self._orchestrator
        if self._llm is None:
            self._llm = GroqClient(self.settings)
        if self._knowledge is None:
            self._knowledge = KnowledgeDB(self.settings)
        relevance = RelevanceEngine(self._llm, self.context, self.settings)
        responder = ControlledResponse(self._llm, self._knowledge, self.context, self.settings)
        notes = NoteCapture(self._llm, self._knowledge, self.state, self.context)
        self._orchestrator = Orchestrator(
            self.settings, self.state, self.context, relevance, responder, notes,
            self._output, emit=self._emit,
        )
        return self._orchestrator

    @property
    def knowledge(self) -> KnowledgeDB:
        if self._knowledge is None:
            self._knowledge = KnowledgeDB(self.settings)
        return self._knowledge

    @property
    def output(self) -> OutputDispatcher:
        return self._output

    # --- session lifecycle
    def start_session(
        self,
        session_id: str | None = None,
        title: str | None = None,
        participants: list[str] | None = None,
    ) -> str:
        sid = session_id or uuid4().hex
        self.state.create_session(sid, title=title, participants=participants)
        # rehydrate context window from persisted history (cross-restart resume)
        self.context.hydrate(sid, self.state.recent_messages(sid, self.settings.context_window))
        self.log.info("session started: %s title=%s", sid, title or "(untitled)")
        return sid

    def end_session(self, session_id: str) -> SessionSummary:
        if self._orchestrator is not None:
            self._orchestrator.end_session(session_id)
        self.state.end_session(session_id)
        row = self.state.get_session(session_id)
        participants = []
        if row and row["participants"]:
            import json as _json
            try:
                participants = _json.loads(row["participants"])
            except Exception:
                pass
        return SessionSummary(
            session_id=session_id,
            title=row["title"] if row else None,
            participants=participants,
            started_at=row["started_at"] if row else None,
            ended_at=row["ended_at"] if row else None,
            message_count=self.state.count_messages(session_id),
            note_count=self.state.count_notes(session_id),
        )

    # --- ingest
    async def ingest(self, msg: Message) -> RelevanceDecision:
        return self.ingest_sync(msg)

    def ingest_sync(self, msg: Message) -> RelevanceDecision:
        return self._ensure_orchestrator().ingest(msg)

    def should_respond(self, msg: Message) -> RelevanceDecision:
        """Relevance check only — no state write, no response generated."""
        if self._llm is None:
            self._llm = GroqClient(self.settings)
        relevance = RelevanceEngine(self._llm, self.context, self.settings)
        mode = "wake" if msg.trigger_type == "wake_word" else "reactive"
        return relevance.decide(msg, mode=mode)

    async def on_silence(self, session_id: str, duration_s: float) -> None:
        self._ensure_orchestrator().on_silence(session_id, duration_s)

    async def on_wake_word(self, session_id: str, prompt: str | None = None) -> None:
        self._ensure_orchestrator().on_wake_word(session_id, prompt)

    # --- knowledge / RAG
    def query(self, question: str, session_id: str | None = None) -> QueryResult:
        if self._llm is None:
            try:
                self._llm = GroqClient(self.settings)
            except Exception:
                self._llm = None  # query falls back to raw note bullets
        engine = QueryEngine(self.settings, self.knowledge, llm=self._llm)
        return engine.query(question, session_id=session_id)

    def export(self, session_id: str, fmt: str = "md") -> str:
        if fmt == "json":
            return export_json(self.state, session_id)
        return export_md(self.state, session_id)

    # --- events
    def on(self, event: str, handler: Any) -> None:
        if event not in self._handlers:
            raise ValueError(f"unknown event: {event}")
        self._handlers[event].append(handler)

    def _emit(self, event: str, payload: Any) -> None:
        for h in self._handlers.get(event, []):
            try:
                h(payload)
            except Exception:
                self.log.exception("handler for %s failed", event)

    # --- connector
    def attach_connector(self, connector: Any) -> None:
        self._connector = connector

    def run(self) -> None:
        if self._connector is None:
            raise RuntimeError("no connector attached")
        self._connector.run(self)
