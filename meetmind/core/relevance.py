"""Relevance Engine — single LLM call with structured JSON output."""

from __future__ import annotations

from pydantic import BaseModel, Field

from meetmind.config import Settings
from meetmind.core.context import ContextListener
from meetmind.llm.client import GroqClient, LLMError
from meetmind.llm.prompts import RELEVANCE_SYSTEM, RELEVANCE_USER_TEMPLATE
from meetmind.logging_setup import get_logger
from meetmind.types import Message, RelevanceDecision, RelevanceMode


class _LLMOut(BaseModel):
    respond: bool
    score: float = Field(ge=0.0, le=1.0)
    reason: str
    mode: RelevanceMode = "reactive"


class RelevanceEngine:
    def __init__(
        self,
        llm: GroqClient,
        context: ContextListener,
        settings: Settings,
    ):
        self.llm = llm
        self.context = context
        self.settings = settings
        self.log = get_logger("meetmind.relevance")

    def decide(self, msg: Message, mode: RelevanceMode = "reactive") -> RelevanceDecision:
        # demo mode bypasses LLM entirely — always respond
        if self.settings.demo_mode:
            self.log.info("demo mode — auto-responding")
            return RelevanceDecision(
                respond=True,
                score=1.0,
                reason="demo_mode",
                mode=mode,
                message_id=msg.id,
            )

        # wake mode bypasses LLM entirely — user explicitly invoked the agent
        if mode == "wake":
            return RelevanceDecision(
                respond=True,
                score=1.0,
                reason="wake word",
                mode="wake",
                message_id=msg.id,
            )

        ctx = self.context.format_for_prompt(msg.session_id)
        user_prompt = RELEVANCE_USER_TEMPLATE.format(
            mode=mode, context=ctx or "(empty)", speaker=msg.speaker, text=msg.text
        )

        try:
            out = self.llm.generate_json(
                RELEVANCE_SYSTEM, user_prompt, _LLMOut,
                temperature=self.settings.relevance_temperature,
                max_tokens=self.settings.relevance_max_tokens,
            )
        except LLMError:
            self.log.exception("relevance LLM failed; defaulting to silent")
            return RelevanceDecision(
                respond=False, score=0.0, reason="llm_error",
                mode=mode, message_id=msg.id,
            )

        threshold = (
            self.settings.relevance_threshold_reactive
            if mode == "reactive"
            else self.settings.relevance_threshold_passive
        )
        respond = bool(out.respond and out.score >= threshold)
        return RelevanceDecision(
            respond=respond,
            score=out.score,
            reason=out.reason,
            mode=mode,
            message_id=msg.id,
        )
