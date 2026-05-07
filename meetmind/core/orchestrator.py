"""Orchestrator — wires Listener -> Relevance -> Responder -> State + Notes."""

from __future__ import annotations

from meetmind.config import Settings
from meetmind.core.context import ContextListener
from meetmind.core.relevance import RelevanceEngine
from meetmind.core.responder import ControlledResponse
from meetmind.knowledge.note_capture import NoteCapture
from meetmind.logging_setup import get_logger
from meetmind.output.dispatcher import OutputDispatcher
from meetmind.state.repo import StateRepository
from meetmind.types import Message, RelevanceDecision, Reply


class Orchestrator:
    def __init__(
        self,
        settings: Settings,
        state: StateRepository,
        context: ContextListener,
        relevance: RelevanceEngine,
        responder: ControlledResponse,
        notes: NoteCapture,
        output: OutputDispatcher,
        emit=None,
    ):
        self.settings = settings
        self.state = state
        self.context = context
        self.relevance = relevance
        self.responder = responder
        self.notes = notes
        self.output = output
        self.emit = emit or (lambda evt, payload: None)
        self.log = get_logger("meetmind.orchestrator")
        self._msg_counter: dict[str, int] = {}

    def ingest(self, msg: Message) -> RelevanceDecision:
        self.state.add_message(msg)
        self.context.add(msg)
        self.emit("transcript", msg)

        mode = "wake" if msg.trigger_type == "wake_word" else "reactive"
        decision = self.relevance.decide(msg, mode=mode)
        self.state.log_decision(decision)
        self.emit("decision", decision)
        self.log.info(
            "decision: respond=%s score=%.2f mode=%s reason=%s",
            decision.respond, decision.score, decision.mode, decision.reason,
        )

        if decision.respond:
            reply = self.responder.respond(msg)
            self.state.add_reply(reply)
            self.output.dispatch(reply)
            self.emit("reply", reply)

        # periodic note capture
        n = self._msg_counter.get(msg.session_id, 0) + 1
        self._msg_counter[msg.session_id] = n
        if n % self.settings.note_capture_every_n == 0:
            for note in self.notes.capture(msg.session_id):
                self.emit("note", note)

        return decision

    def on_silence(self, session_id: str, duration_s: float) -> None:
        # passive trigger — synthesize a "silence" pseudo-message and run relevance
        msg = Message(
            session_id=session_id,
            speaker="system",
            text=f"(silence for {duration_s:.1f}s)",
            trigger_type="silence",
        )
        self.state.add_message(msg)
        self.context.add(msg)
        decision = self.relevance.decide(msg, mode="passive")
        self.state.log_decision(decision)
        self.emit("decision", decision)
        if decision.respond:
            reply = self.responder.respond(msg)
            self.state.add_reply(reply)
            self.output.dispatch(reply)
            self.emit("reply", reply)
        if self.settings.note_capture_on_silence:
            for note in self.notes.capture(session_id):
                self.emit("note", note)

    def on_wake_word(self, session_id: str, prompt: str | None = None) -> Reply | None:
        msg = Message(
            session_id=session_id,
            speaker="user",
            text=prompt or "(wake)",
            trigger_type="wake_word",
        )
        self.state.add_message(msg)
        self.context.add(msg)
        decision = self.relevance.decide(msg, mode="wake")
        self.state.log_decision(decision)
        self.emit("decision", decision)
        reply = self.responder.respond(msg)
        self.state.add_reply(reply)
        self.output.dispatch(reply)
        self.emit("reply", reply)
        return reply

    def end_session(self, session_id: str) -> None:
        if self.settings.note_capture_on_end:
            try:
                for note in self.notes.capture(session_id):
                    self.emit("note", note)
            except (KeyboardInterrupt, Exception) as exc:
                self.log.warning("note capture on end_session skipped: %s", exc)
        self._msg_counter.pop(session_id, None)
