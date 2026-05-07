from __future__ import annotations

from unittest.mock import MagicMock

from meetmind.config import Settings
from meetmind.core.context import ContextListener
from meetmind.core.relevance import RelevanceEngine, _LLMOut
from meetmind.types import Message


def _engine(llm_out: _LLMOut | None = None):
    settings = Settings(
        groq_api_key="x",
        relevance_threshold_reactive=0.6,
        relevance_threshold_passive=0.8,
    )
    ctx = ContextListener(window=10)
    llm = MagicMock()
    if llm_out is not None:
        llm.generate_json.return_value = llm_out
    return RelevanceEngine(llm, ctx, settings), ctx, llm


def test_wake_mode_bypasses_llm():
    eng, _, llm = _engine()
    msg = Message(session_id="s1", text="status?")
    d = eng.decide(msg, mode="wake")
    assert d.respond is True
    assert d.score == 1.0
    assert d.mode == "wake"
    llm.generate_json.assert_not_called()


def test_reactive_threshold_blocks_low_score():
    eng, _, _ = _engine(_LLMOut(respond=True, score=0.4, reason="weak", mode="reactive"))
    d = eng.decide(Message(session_id="s1", text="hmm"), mode="reactive")
    assert d.respond is False  # score 0.4 < 0.6 threshold


def test_reactive_threshold_passes():
    eng, _, _ = _engine(_LLMOut(respond=True, score=0.85, reason="direct Q", mode="reactive"))
    d = eng.decide(Message(session_id="s1", text="what about pricing?"), mode="reactive")
    assert d.respond is True


def test_passive_uses_higher_threshold():
    eng, _, _ = _engine(_LLMOut(respond=True, score=0.7, reason="silence", mode="passive"))
    d = eng.decide(Message(session_id="s1", text=""), mode="passive")
    assert d.respond is False  # 0.7 < 0.8 passive threshold


def test_respond_false_overrides_score():
    eng, _, _ = _engine(_LLMOut(respond=False, score=0.95, reason="small talk", mode="reactive"))
    d = eng.decide(Message(session_id="s1", text="cool"), mode="reactive")
    assert d.respond is False
