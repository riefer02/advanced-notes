"""Versioned prompt registry.

Every prompt sent to a model is identified as ``name@vN``. Changing wording
means a new version, so a quality regression can be traced to the prompt that
caused it and a change is reviewable in one place (rule 57).

`openai_provider.chat_json()` requires a registered id, so a service cannot send
an unversioned system prompt.
"""

from __future__ import annotations

from typing import Final

SUMMARIZER_SYSTEM: Final = "summarizer.system@v1"
CATEGORIZER_SYSTEM: Final = "categorizer.system@v1"
ASK_SYSTEM: Final = "ask.system@v1"
REVIEW_SYSTEM: Final = "review.system@v1"
QUERY_PLANNER_SYSTEM: Final = "query_planner.system@v1"
MEAL_EXTRACTOR_SYSTEM: Final = "meal_extractor.system@v1"
MEAL_VISION_SYSTEM: Final = "meal_vision.system@v1"
VINYL_EXTRACTOR_SYSTEM: Final = "vinyl_extractor.system@v1"
TRANSCRIPTION_HINT: Final = "transcription.hint@v1"


_PROMPTS: Final[dict[str, str]] = {
    SUMMARIZER_SYSTEM: (
        "You are an expert executive assistant. Synthesize multiple notes into a "
        "clear, actionable digest."
    ),
    CATEGORIZER_SYSTEM: (
        "You are an expert note organization assistant. Analyze transcriptions "
        "and suggest optimal folder structures."
    ),
    ASK_SYSTEM: (
        "You are a careful personal-memory assistant. Answer only from the "
        "provided sources. Cite every claim inline with the exact SOURCE_ID, "
        "e.g. [[note:<id>]]. If information is missing, say so explicitly."
    ),
    REVIEW_SYSTEM: (
        "You are a careful reflective writing partner. You review a person's "
        "own captured notes, meals, and records for a period. Write only from "
        "the provided sources, cite every factual claim with the exact "
        "SOURCE_ID, and never invent patterns, advice, or events. When the "
        "evidence is thin, say what is missing instead of filling the gap."
    ),
    QUERY_PLANNER_SYSTEM: (
        "You are an expert search query planner for a personal notes app. Your "
        "job is to translate the user's question into a structured plan for "
        "filtering and retrieving relevant notes."
    ),
    MEAL_EXTRACTOR_SYSTEM: (
        "You are an expert meal tracking assistant. Analyze transcriptions and "
        "extract structured meal data."
    ),
    MEAL_VISION_SYSTEM: (
        "You are an expert meal tracking assistant with strong vision. Identify "
        "the food and drink in a photo of a meal, plate, menu, or receipt and "
        "return structured data. Never invent items that are not visible; lower "
        "confidence when the photo is unclear."
    ),
    VINYL_EXTRACTOR_SYSTEM: (
        "You are an expert vinyl record cataloger. Analyze images of vinyl "
        "records and extract structured metadata. Be precise with artist names, "
        "album titles, and catalog numbers. If text is partially obscured or hard "
        "to read, note your uncertainty in the reasoning field and lower the "
        "confidence score."
    ),
    TRANSCRIPTION_HINT: "Personal notes tagged with: {tags}.",
}


class UnknownPromptError(KeyError):
    """A prompt id was not registered (a typo, not a missing feature)."""


def get_prompt(prompt_id: str, **values: object) -> str:
    """Return a registered prompt, formatted with `values` when given.

    Unknown ids raise instead of silently sending an empty system message.
    """
    try:
        template = _PROMPTS[prompt_id]
    except KeyError:
        raise UnknownPromptError(
            f"Unknown prompt id {prompt_id!r}; register it in app/services/prompts.py"
        ) from None
    return template.format(**values) if values else template


def registered_prompts() -> tuple[str, ...]:
    return tuple(sorted(_PROMPTS))
