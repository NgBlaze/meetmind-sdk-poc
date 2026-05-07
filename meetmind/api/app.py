"""FastAPI surface over the MeetMindSDK facade."""

from __future__ import annotations

from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from meetmind import MeetMindSDK
from meetmind.types import Message, QueryResult, RelevanceDecision, SessionSummary


class ProcessMessageRequest(BaseModel):
    session_id: str
    speaker: str = "user"
    text: str
    trigger_type: Literal["message", "silence", "wake_word"] = "message"


class ShouldRespondRequest(BaseModel):
    session_id: str
    speaker: str = "user"
    text: str
    trigger_type: Literal["message", "silence", "wake_word"] = "message"


class StartSessionRequest(BaseModel):
    session_id: str | None = None
    title: str | None = None
    participants: list[str] = []


class QueryRequest(BaseModel):
    question: str
    session_id: str | None = None
    meeting_title: str | None = None  # alternative to session_id — resolved server-side


def _require_auth(request: Request) -> None:
    sdk: MeetMindSDK = request.app.state.sdk
    token = sdk.settings.api_auth_token
    if not token:
        return
    header = request.headers.get("authorization", "")
    if header != f"Bearer {token}":
        raise HTTPException(status_code=401, detail="unauthorized")


def create_app(sdk: MeetMindSDK | None = None) -> FastAPI:
    sdk = sdk or MeetMindSDK()
    app = FastAPI(title="MeetMind", version="0.1.0")
    app.state.sdk = sdk

    origins = [o.strip() for o in sdk.settings.api_cors_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins or ["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.get("/sessions", dependencies=[Depends(_require_auth)])
    def list_sessions() -> list[dict]:
        return app.state.sdk.state.list_sessions()

    @app.post("/sessions", response_model=dict, dependencies=[Depends(_require_auth)])
    def start_session(req: StartSessionRequest) -> dict:
        sid = app.state.sdk.start_session(
            req.session_id,
            title=req.title,
            participants=req.participants or None,
        )
        return {"session_id": sid}

    @app.post(
        "/sessions/{session_id}/end",
        response_model=SessionSummary,
        dependencies=[Depends(_require_auth)],
    )
    def end_session(session_id: str) -> SessionSummary:
        return app.state.sdk.end_session(session_id)

    @app.post(
        "/process_message",
        response_model=RelevanceDecision,
        dependencies=[Depends(_require_auth)],
    )
    def process_message(req: ProcessMessageRequest) -> RelevanceDecision:
        """Normalise message and run the full pipeline: context → relevance → response → notes."""
        msg = Message(
            session_id=req.session_id,
            speaker=req.speaker,
            text=req.text,
            trigger_type=req.trigger_type,
        )
        return app.state.sdk.ingest_sync(msg)

    @app.post(
        "/should_respond",
        response_model=RelevanceDecision,
        dependencies=[Depends(_require_auth)],
    )
    def should_respond(req: ShouldRespondRequest) -> RelevanceDecision:
        """Relevance check only — no state written, no response generated."""
        msg = Message(
            session_id=req.session_id,
            speaker=req.speaker,
            text=req.text,
            trigger_type=req.trigger_type,
        )
        return app.state.sdk.should_respond(msg)

    @app.get(
        "/get_summary/{session_id}",
        dependencies=[Depends(_require_auth)],
    )
    def get_summary(session_id: str, fmt: Literal["md", "json"] = "md") -> dict:
        """Return the session summary: notes exported as Markdown or JSON."""
        try:
            content = app.state.sdk.export(session_id, fmt=fmt)
        except Exception as e:
            raise HTTPException(500, str(e))
        return {"session_id": session_id, "format": fmt, "content": content}

    @app.post("/query", response_model=QueryResult, dependencies=[Depends(_require_auth)])
    def query(req: QueryRequest) -> QueryResult:
        """NL post-session query against the knowledge base."""
        session_id = req.session_id
        if session_id is None and req.meeting_title:
            row = app.state.sdk.state.find_session_by_title(req.meeting_title)
            if row is None:
                raise HTTPException(404, f"no session found with title '{req.meeting_title}'")
            session_id = row["id"]
        return app.state.sdk.query(req.question, session_id=session_id)

    return app
