"""Thin Groq client wrapper.

Exposes generate() and generate_json(). The JSON variant uses Groq's
response_format={"type": "json_object"} mode, then validates with pydantic.
"""

from __future__ import annotations

import json
import time
from typing import Any, TypeVar

from groq import Groq
from pydantic import BaseModel, ValidationError

from meetmind.config import Settings
from meetmind.logging_setup import get_logger

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class GroqClient:
    def __init__(self, settings: Settings):
        if not settings.groq_api_key:
            raise LLMError("GROQ_API_KEY not set")
        self.settings = settings
        self.log = get_logger("meetmind.llm")
        self._client = Groq(api_key=settings.groq_api_key, timeout=settings.groq_timeout_s)

    def generate(
        self,
        system: str,
        user: str,
        *,
        temperature: float = 0.4,
        max_tokens: int = 512,
    ) -> str:
        return self._call(system, user, temperature, max_tokens, json_mode=False)

    def generate_json(
        self,
        system: str,
        user: str,
        schema: type[T],
        *,
        temperature: float = 0.2,
        max_tokens: int = 512,
    ) -> T:
        raw = self._call(system, user, temperature, max_tokens, json_mode=True)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            raise LLMError(f"LLM returned invalid JSON: {e}\n{raw}") from e
        try:
            return schema.model_validate(data)
        except ValidationError as e:
            raise LLMError(f"LLM JSON failed schema {schema.__name__}: {e}\n{raw}") from e

    def _call(
        self,
        system: str,
        user: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> str:
        last_err: Exception | None = None
        base = self.settings.groq_retry_backoff_base
        for attempt in range(self.settings.groq_max_retries):
            try:
                kwargs: dict[str, Any] = {
                    "model": self.settings.groq_model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                }
                if json_mode:
                    kwargs["response_format"] = {"type": "json_object"}
                resp = self._client.chat.completions.create(**kwargs)
                content = resp.choices[0].message.content or ""
                return content.strip()
            except Exception as e:  # network / timeout / api errors
                last_err = e
                wait = base**attempt
                self.log.warning("Groq call failed (attempt %d): %s; sleeping %ds",
                                 attempt + 1, e, wait)
                time.sleep(wait)
        raise LLMError(f"Groq call failed after {self.settings.groq_max_retries} attempts: {last_err}")
