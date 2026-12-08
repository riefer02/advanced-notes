"""
Centralized OpenAI client + model configuration.

This keeps AI-related configuration DRY and consistent across endpoints/services.
Every client is built with an explicit timeout and retry budget: the SDK
default timeout is 10 minutes, which can pin sync gunicorn workers.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Generic, TypeVar

from openai import OpenAI
from pydantic import BaseModel

from app.config import Config

from .prompts import get_prompt


def build_openai_client(
    api_key: str | None = None,
    *,
    timeout: float | None = None,
    max_retries: int | None = None,
) -> OpenAI:
    key = api_key or Config.OPENAI_API_KEY
    if not key:
        raise ValueError("OPENAI_API_KEY is required for OpenAI-backed features")
    return OpenAI(
        api_key=key,
        timeout=timeout or Config.OPENAI_TIMEOUT_SECONDS,
        max_retries=Config.OPENAI_MAX_RETRIES if max_retries is None else max_retries,
    )


@lru_cache(maxsize=1)
def get_openai_client() -> OpenAI:
    return build_openai_client()


@lru_cache(maxsize=1)
def get_transcription_client() -> OpenAI:
    # Transcription is the longest single call; do not retry it inside the
    # request budget. A failed upload is retried by the user with the blob
    # still available in the UI.
    return build_openai_client(
        timeout=Config.OPENAI_TRANSCRIPTION_TIMEOUT_SECONDS,
        max_retries=0,
    )


def chat_model() -> str:
    return Config.OPENAI_MODEL


# Models that document `reasoning_effort="none"`. GPT-6 Astra, GPT-6.1 Sol,
# o-series, and gpt-4o* either reject "none" or don't accept the parameter.
_NONE_REASONING_MODEL_PREFIXES = ("gpt-6-luna", "gpt-6.1-terra", "gpt-6-sol")


def chat_reasoning_extra_body(model: str | None = None) -> dict[str, object] | None:
    """Return the configured reasoning effort only for models that accept it.

    The default ("none") keeps short structured-output calls fast and allows
    `temperature`; the API rejects custom temperature when reasoning effort is
    anything else. Only GPT-6 Luna, GPT-6.1 Terra, and GPT-6 Sol document
    "none" support. Other models get no override and keep their default effort
    instead of receiving an invalid "none" (Astra/Sol) or an unsupported
    parameter (gpt-4o*).

    Sent through ``extra_body`` because the installed OpenAI SDK (2.7.1)
    predates the "none" effort level and doesn't include it in its Literal type.
    """
    resolved = model or chat_model()
    if resolved.startswith(_NONE_REASONING_MODEL_PREFIXES):
        return {"reasoning_effort": Config.OPENAI_REASONING_EFFORT}
    return None


def embedding_model() -> str:
    # Default is set in Config; override via OPENAI_EMBEDDING_MODEL.
    return getattr(Config, "OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")


def transcribe_model() -> str:
    return Config.TRANSCRIBE_MODEL


def vision_model() -> str:
    """Model for image extraction; registry-owned so call sites stay literal-free."""
    return Config.OPENAI_VISION_MODEL


class TokenUsage(BaseModel):
    """Token counts from a completion; zero-filled when the API omits them."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    @classmethod
    def from_completion(cls, completion: Any) -> TokenUsage | None:
        usage = getattr(completion, "usage", None)
        if usage is None:
            return None
        # Embeddings report prompt/total only; chat adds completion.
        return cls(
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
            total_tokens=getattr(usage, "total_tokens", 0) or 0,
        )


class ModelResponseError(ValueError):
    """The model returned no parsed object for a structured-output request."""


_TModel = TypeVar("_TModel", bound=BaseModel)


@dataclass(frozen=True)
class ChatJsonResult(Generic[_TModel]):
    """Parsed structured output plus the metadata every caller needs."""

    parsed: _TModel
    usage: TokenUsage | None
    model: str
    latency_ms: float


def chat_json(
    response_model: type[_TModel],
    *,
    prompt_id: str,
    user: str | list[dict[str, Any]],
    client: OpenAI | None = None,
    model: str | None = None,
    temperature: float = 0.3,
) -> ChatJsonResult[_TModel]:
    """Run one structured-output chat call and normalize the result.

    The single choke point for model calls: messages, reasoning override,
    response schema, usage extraction and latency all live here, so callers
    cannot drift (rule 52/53/58/59). `prompt_id` must be registered in
    `services.prompts`, which keeps every prompt versioned (rule 57). `user`
    accepts a content-part list for vision requests.
    """
    resolved_model = model or chat_model()
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": get_prompt(prompt_id)},
        {"role": "user", "content": user},
    ]

    started = time.perf_counter()
    completion = (client or get_openai_client()).beta.chat.completions.parse(
        model=resolved_model,
        messages=messages,
        response_format=response_model,
        temperature=temperature,
        extra_body=chat_reasoning_extra_body(resolved_model),
    )
    latency_ms = (time.perf_counter() - started) * 1000

    parsed = completion.choices[0].message.parsed
    if parsed is None:
        raise ModelResponseError("OpenAI returned an empty structured response")

    return ChatJsonResult(
        parsed=parsed,
        usage=TokenUsage.from_completion(completion),
        model=resolved_model,
        latency_ms=latency_ms,
    )
