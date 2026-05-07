"""KnowledgeDB — thin wrapper over a persistent ChromaDB collection of notes."""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings
from chromadb.utils import embedding_functions

from meetmind.config import Settings
from meetmind.logging_setup import get_logger
from meetmind.types import Note

def _build_embed_fn(settings: Settings):
    """Use sentence-transformers if installed (rag-extras), else Chroma's default ONNX."""
    if settings.embedding_use_default_onnx:
        try:
            return embedding_functions.SentenceTransformerEmbeddingFunction(
                model_name=settings.embedding_model
            )
        except Exception:
            return embedding_functions.DefaultEmbeddingFunction()
    return embedding_functions.SentenceTransformerEmbeddingFunction(
        model_name=settings.embedding_model
    )


class KnowledgeDB:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.log = get_logger("meetmind.knowledge")
        Path(settings.chroma_path).mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(
            path=str(settings.chroma_path),
            settings=ChromaSettings(anonymized_telemetry=settings.chroma_telemetry),
        )
        self._embed_fn = _build_embed_fn(settings)
        self._collection = self._client.get_or_create_collection(
            name=settings.chroma_collection, embedding_function=self._embed_fn
        )

    def add_note(self, note: Note, meeting_title: str | None = None) -> str:
        # Deterministic id so duplicate (session, kind, text) triples upsert cleanly.
        key = f"{note.session_id}|{note.kind}|{note.text.strip().lower()}"
        chroma_id = hashlib.sha1(key.encode("utf-8")).hexdigest()
        metadata = {
            "session_id": note.session_id,
            "meeting_title": meeting_title or "",
            "kind": note.kind,
            "speaker": note.speaker or "",
            "owner": note.owner or "",
            "due": note.due or "",
            "captured_at": (note.captured_at or datetime.utcnow()).isoformat(),
        }
        self._collection.upsert(
            ids=[chroma_id], documents=[note.text], metadatas=[metadata]
        )
        return chroma_id

    def query(
        self,
        text: str,
        top_k: int = 5,
        session_id: str | None = None,
    ) -> list[dict[str, Any]]:
        where = {"session_id": session_id} if session_id else None
        res = self._collection.query(
            query_texts=[text],
            n_results=top_k,
            where=where,
        )
        out: list[dict[str, Any]] = []
        ids = (res.get("ids") or [[]])[0]
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        for i, doc in enumerate(docs):
            out.append({
                "id": ids[i] if i < len(ids) else None,
                "text": doc,
                "metadata": metas[i] if i < len(metas) else {},
                "distance": dists[i] if i < len(dists) else None,
            })
        return out

    def count(self) -> int:
        return self._collection.count()
