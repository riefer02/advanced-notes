"""
Ask service: given a question, a QueryPlan, and retrieved notes, produce an answer.

The answer is a markdown response with citations referencing note IDs.
"""

from __future__ import annotations

import re

from openai import OpenAI, OpenAIError
from pydantic import BaseModel, Field

from .openai_provider import build_openai_client, chat_model, chat_reasoning_extra_body
from .query_planner import QueryPlan

#: Inline citation spellings models produce: 【note:<id>】, [[note:<id>]], [note:<id>].
INLINE_CITATION_PATTERN = re.compile(
    r"【\s*(?P<cjk>(?:note|meal|vinyl):[^】\s]+?)\s*】"
    r"|\[\[\s*(?P<double>(?:note|meal|vinyl):[^\]\s]+?)\s*\]\]"
    r"|\[(?P<single>(?:note|meal|vinyl):[^\]\s]+?)\]",
    re.IGNORECASE,
)


def extract_inline_citation_ids(markdown: str) -> list[str]:
    """Return inline-cited source IDs in first-seen order, de-duplicated."""
    ids: list[str] = []
    seen: set[str] = set()
    for match in INLINE_CITATION_PATTERN.finditer(markdown or ""):
        source_id = match.group("cjk") or match.group("double") or match.group("single")
        if not source_id:
            continue
        key = source_id.lower()
        if key in seen:
            continue
        seen.add(key)
        ids.append(source_id)
    return ids


class AskAnswer(BaseModel):
    answer_markdown: str = Field(description="A helpful, well-structured answer in markdown.")
    cited_source_ids: list[str] = Field(
        default_factory=list,
        description=(
            "List of source IDs that support the answer, using the provided "
            "SOURCE_ID values (note:<id>, meal:<id>, vinyl:<id>)."
        ),
    )
    cited_note_ids: list[str] = Field(
        default_factory=list,
        description="Legacy note-only citations; prefer cited_source_ids.",
    )
    followups: list[str] = Field(
        default_factory=list,
        description="Suggested follow-up questions the user might ask next.",
    )


class TokenUsageInfo(BaseModel):
    """Token usage information from OpenAI API response."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class AskResult(BaseModel):
    """Result of ask including usage info."""

    answer: AskAnswer
    usage: TokenUsageInfo | None = None
    model: str = ""


class RetrievedSource(BaseModel):
    kind: str
    source_id: str
    title: str
    updated_at: str
    date: str | None = None
    tags: list[str]
    snippet: str
    score: float
    content_excerpt: str


class AskService:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        client: OpenAI | None = None,
    ):
        self.client = client or build_openai_client(api_key)
        self.model = model or chat_model()

    def answer(
        self,
        question: str,
        plan: QueryPlan,
        sources: list[RetrievedSource],
        return_usage: bool = False,
    ) -> AskAnswer | AskResult:
        prompt = self._build_prompt(question=question, plan=plan, sources=sources)
        try:
            completion = self.client.beta.chat.completions.parse(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a careful personal-memory assistant. "
                            "Answer only from the provided sources. Cite every claim "
                            "inline with the exact SOURCE_ID, e.g. [[note:<id>]]. "
                            "If information is missing, say so explicitly."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                response_format=AskAnswer,
                temperature=0.2,
                extra_body=chat_reasoning_extra_body(self.model),
            )
            result = completion.choices[0].message.parsed
            if not result:
                raise ValueError("OpenAI returned empty answer")

            if return_usage:
                usage_info = None
                if completion.usage:
                    usage_info = TokenUsageInfo(
                        prompt_tokens=completion.usage.prompt_tokens,
                        completion_tokens=completion.usage.completion_tokens,
                        total_tokens=completion.usage.total_tokens,
                    )
                return AskResult(
                    answer=result,
                    usage=usage_info,
                    model=self.model,
                )

            return result
        except OpenAIError as e:
            print(f"OpenAI API error during ask answer: {e}")
            raise

    def _build_prompt(self, question: str, plan: QueryPlan, sources: list[RetrievedSource]) -> str:
        source_blocks = []
        for source in sources:
            source_blocks.append(
                "\n".join(
                    [
                        f"SOURCE_ID: {source.source_id}",
                        f"KIND: {source.kind}",
                        f"TITLE: {source.title}",
                        f"UPDATED_AT: {source.updated_at}",
                        f"TAGS: {', '.join(source.tags)}",
                        f"SCORE: {source.score:.3f}",
                        "CONTENT_EXCERPT:",
                        source.content_excerpt,
                    ]
                )
            )

        sources_text = "\n\n---\n\n".join(source_blocks) if source_blocks else "(no sources)"

        return f"""USER QUESTION:\n\"\"\"{question}\"\"\"\n\nQUERY PLAN (for context):\n{plan.model_dump_json()}\n\nRETRIEVED SOURCES:\n\"\"\"\n{sources_text}\n\"\"\"\n\nTASK:\n1) Answer the question using only the retrieved sources.\n2) Write a clear markdown response.\n3) Cite each claim inline, immediately after the sentence it supports, using an exact SOURCE_ID marker: [[note:<id>]], [[meal:<id>]], or [[vinyl:<id>]].\n4) Also list every SOURCE_ID you used in cited_source_ids. Do not add a separate \"Sources\" section; the app renders the source list itself.\n5) If you cannot answer, explain what is missing.\n"""
