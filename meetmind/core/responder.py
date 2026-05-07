"""ControlledResponse — RAG-augmented reply generation."""

from __future__ import annotations

from meetmind.config import Settings
from meetmind.core.context import ContextListener
from meetmind.knowledge.store import KnowledgeDB
from meetmind.llm.client import GroqClient, LLMError
from meetmind.llm.prompts import RESPONDER_SYSTEM, RESPONDER_USER_TEMPLATE
from meetmind.logging_setup import get_logger
from meetmind.types import Message, Reply


class ControlledResponse:
    def __init__(
        self,
        llm: GroqClient,
        knowledge: KnowledgeDB,
        context: ContextListener,
        settings: Settings,
    ):
        self.llm = llm
        self.knowledge = knowledge
        self.context = context
        self.settings = settings
        self.log = get_logger("meetmind.responder")

    def respond(self, msg: Message, *, current_session_only: bool | None = None) -> Reply:
        notes_text = "(none)"
        chunks: list[dict] = []
        if self.settings.rag_enabled:
            scope_current = (
                self.settings.rag_current_session_only
                if current_session_only is None
                else current_session_only
            )
            chunks = self.knowledge.query(
                text=msg.text,
                top_k=self.settings.rag_top_k,
                session_id=msg.session_id if scope_current else None,
            )
            if chunks:
                notes_text = "\n".join(
                    f"- [{c['metadata'].get('kind', '?')} | "
                    f"session={c['metadata'].get('session_id', '?')}] {c['text']}"
                    for c in chunks
                )

        ctx = self.context.format_for_prompt(
            msg.session_id, max_chars=self.settings.context_prompt_max_chars
        )
        user_prompt = RESPONDER_USER_TEMPLATE.format(
            notes=notes_text,
            context=ctx or "(empty)",
            speaker=msg.speaker,
            text=msg.text,
        )
        try:
            text = self.llm.generate(
                RESPONDER_SYSTEM, user_prompt,
                temperature=self.settings.responder_temperature,
                max_tokens=self.settings.responder_max_tokens,
            )
        except LLMError:
            self.log.exception("responder LLM failed")
            text = "(I had trouble generating a reply just now.)"

        return Reply(
            message_id=msg.id,
            text=text,
            spoken=False,
            rag_chunks_used=chunks,
        )
