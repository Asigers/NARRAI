"""Structured LLM client backed by instructor + openai.

instructor handles:
- Automatic Pydantic validation of the model response.
- Retry on validation failure (up to max_retries).
- Compatibility with any OpenAI-compatible endpoint via Mode.JSON
  (prompt-based schema injection, no response_format header needed).
"""

from __future__ import annotations

from typing import TypeVar, Type

import instructor
from openai import OpenAI

from ..config import get_settings

T = TypeVar("T")


class LLMError(RuntimeError):
    pass


class LLMClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float = 60.0,
    ) -> None:
        s = get_settings()
        self.model = model or s.llm_model
        raw = OpenAI(
            base_url=(base_url or s.llm_base_url).rstrip("/"),
            api_key=api_key or s.llm_api_key,
            timeout=timeout,
        )
        # Mode.JSON: injects schema into the prompt — works with any
        # OpenAI-compatible provider regardless of response_format support.
        self._client = instructor.from_openai(raw, mode=instructor.Mode.JSON)

    def complete(
        self,
        response_model: Type[T],
        messages: list[dict],
        temperature: float = 0.4,
        max_tokens: int = 2048,
        max_retries: int = 3,
    ) -> T:
        return self._client.chat.completions.create(
            model=self.model,
            response_model=response_model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            max_retries=max_retries,
        )

