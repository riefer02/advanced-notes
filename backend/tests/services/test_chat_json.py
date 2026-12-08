"""Unit tests for the shared structured-output helper (no network)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from app.services.openai_provider import ModelResponseError, TokenUsage, chat_json


class Answer(BaseModel):
    text: str


class _Recorder:
    def __init__(self, parsed, usage=None):
        self.parsed = parsed
        self.usage = usage
        self.kwargs: dict | None = None

    def parse(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(parsed=self.parsed))],
            usage=self.usage,
        )


def _client(recorder: _Recorder):
    return SimpleNamespace(
        beta=SimpleNamespace(chat=SimpleNamespace(completions=recorder))
    )


def test_returns_parsed_output_and_usage():
    recorder = _Recorder(
        Answer(text="hi"),
        SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15),
    )

    result = chat_json(
        Answer,
        client=_client(recorder),
        model="test-model",
        system="be brief",
        user="hello",
        temperature=0.2,
    )

    assert result.parsed.text == "hi"
    assert result.model == "test-model"
    assert result.latency_ms >= 0
    assert result.usage == TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15)


def test_builds_system_and_user_messages():
    recorder = _Recorder(Answer(text="hi"))

    chat_json(
        Answer,
        client=_client(recorder),
        model="test-model",
        system="be brief",
        user="hello",
        temperature=0.1,
    )

    assert recorder.kwargs["model"] == "test-model"
    assert recorder.kwargs["response_format"] is Answer
    assert recorder.kwargs["temperature"] == 0.1
    assert recorder.kwargs["messages"] == [
        {"role": "system", "content": "be brief"},
        {"role": "user", "content": "hello"},
    ]


def test_multimodal_content_is_passed_through():
    recorder = _Recorder(Answer(text="hi"))
    content = [
        {"type": "text", "text": "what is this"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,xx"}},
    ]

    chat_json(
        Answer,
        client=_client(recorder),
        model="test-model",
        system="look",
        user=content,
    )

    assert recorder.kwargs["messages"][1]["content"] is content


def test_empty_parsed_response_raises():
    recorder = _Recorder(None)

    with pytest.raises(ModelResponseError):
        chat_json(
            Answer,
            client=_client(recorder),
            model="test-model",
            system="be brief",
            user="hello",
        )


def test_missing_usage_is_none():
    recorder = _Recorder(Answer(text="hi"))

    result = chat_json(
        Answer,
        client=_client(recorder),
        model="test-model",
        system="be brief",
        user="hello",
    )

    assert result.usage is None
