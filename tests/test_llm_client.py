from __future__ import annotations

from unittest.mock import MagicMock, patch

from pydantic import BaseModel

from meetmind.config import Settings
from meetmind.llm.client import GroqClient, LLMError


class _Schema(BaseModel):
    respond: bool
    score: float


def _settings() -> Settings:
    return Settings(groq_api_key="test-key", groq_max_retries=1)


def _mock_completion(content: str):
    msg = MagicMock()
    msg.content = content
    choice = MagicMock()
    choice.message = msg
    resp = MagicMock()
    resp.choices = [choice]
    return resp


def test_generate_returns_text():
    with patch("meetmind.llm.client.Groq") as G:
        client_mock = MagicMock()
        client_mock.chat.completions.create.return_value = _mock_completion("hello")
        G.return_value = client_mock
        out = GroqClient(_settings()).generate("sys", "usr")
    assert out == "hello"


def test_generate_json_validates():
    payload = '{"respond": true, "score": 0.9}'
    with patch("meetmind.llm.client.Groq") as G:
        client_mock = MagicMock()
        client_mock.chat.completions.create.return_value = _mock_completion(payload)
        G.return_value = client_mock
        out = GroqClient(_settings()).generate_json("sys", "usr", _Schema)
    assert out.respond is True
    assert out.score == 0.9


def test_generate_json_raises_on_invalid_json():
    with patch("meetmind.llm.client.Groq") as G:
        client_mock = MagicMock()
        client_mock.chat.completions.create.return_value = _mock_completion("not-json")
        G.return_value = client_mock
        try:
            GroqClient(_settings()).generate_json("sys", "usr", _Schema)
        except LLMError:
            return
    raise AssertionError("expected LLMError")
