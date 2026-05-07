"""Post-session NL query.

Two backends:
  - default: Chroma top-k retrieval + Groq LLM synthesis (no extra deps)
  - rag-extras (optional): LlamaIndex VectorStoreIndex over the same Chroma
    collection, exposed via `as_query_engine()` for advanced retrieval.
"""

from __future__ import annotations

from meetmind.config import Settings
from meetmind.knowledge.store import KnowledgeDB
from meetmind.llm.client import GroqClient, LLMError
from meetmind.logging_setup import get_logger
from meetmind.types import Note, QueryResult

_QUERY_SYSTEM = """You are MeetMind's post-session query engine. Answer the user's question using ONLY the provided notes from past meetings. If the notes don't contain the answer, say so plainly. When citing a source, use the meeting title if available, otherwise the session id, e.g. "(Sprint Planning)" or "(session=abc123)".

Be concise (1-3 sentences)."""

_QUERY_USER = """Question: {question}

Retrieved notes:
{notes}

Answer:"""


class QueryEngine:
    def __init__(
        self,
        settings: Settings,
        knowledge: KnowledgeDB,
        llm: GroqClient | None = None,
    ):
        self.settings = settings
        self.knowledge = knowledge
        self.llm = llm
        self.log = get_logger("meetmind.query")

    def query(self, question: str, session_id: str | None = None) -> QueryResult:
        chunks = self.knowledge.query(
            text=question,
            top_k=self.settings.rag_top_k,
            session_id=session_id,
        )
        if not chunks:
            return QueryResult(
                question=question,
                answer="No relevant notes were found.",
                source_notes=[],
            )

        notes_block = "\n".join(
            f"- [{c['metadata'].get('kind', '?')} | "
            f"{c['metadata'].get('meeting_title') or ('session=' + c['metadata'].get('session_id', '?'))}] "
            f"{c['text']}"
            for c in chunks
        )
        source_notes = [_chunk_to_note(c) for c in chunks]

        if self.llm is None:
            return QueryResult(
                question=question,
                answer=notes_block,
                source_notes=source_notes,
            )
        try:
            answer = self.llm.generate(
                _QUERY_SYSTEM,
                _QUERY_USER.format(question=question, notes=notes_block),
                temperature=self.settings.query_temperature,
                max_tokens=self.settings.query_max_tokens,
            )
        except LLMError:
            self.log.exception("query LLM failed; returning raw notes")
            answer = notes_block
        return QueryResult(question=question, answer=answer, source_notes=source_notes)


def _chunk_to_note(chunk: dict) -> Note:
    md = chunk.get("metadata") or {}
    return Note(
        id=chunk.get("id") or "",
        session_id=md.get("session_id", ""),
        kind=md.get("kind", "key_point"),
        text=chunk.get("text", ""),
        speaker=md.get("speaker") or None,
        owner=md.get("owner") or None,
        due=md.get("due") or None,
    )
