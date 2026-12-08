"""Capture pipeline: categorize a transcript, save the note, enrich it.

The `/transcribe` handler used to interleave quota reservation, categorization
degradation, note construction, embedding and todo fan-out — 166 lines of
business rules in a controller (rule 1). The steps are separated here so the
route keeps orchestration and the failure cleanup it owns.

Ordering matters: `save_note()` is the commit point. Everything after it is
best-effort and must never make the route believe the capture was lost.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from ..models import NoteMetadata
from .ai_categorizer import CategoryAction, CategorySuggestion
from .resilience import RequestBudget, with_fallback

logger = logging.getLogger(__name__)

# Skip optional enrichment when too little of the request budget is left.
_CATEGORIZE_MIN_REMAINING = 20.0
_EMBED_MIN_REMAINING = 15.0


def fallback_category() -> CategorySuggestion:
    """Degraded categorization used when the AI provider is unavailable."""
    stamp = datetime.now(UTC).strftime("%Y-%m-%d-%H%M%S")
    return CategorySuggestion(
        action=CategoryAction.CREATE_FOLDER,
        title="Voice note",
        summary="Categorization unavailable; saved to inbox.",
        folder_path="inbox",
        filename=f"note-{stamp}.md",
        tags=[],
        confidence=0.0,
        reasoning="Categorization unavailable; saved to inbox",
        todos=[],
    )


@dataclass(frozen=True)
class NoteDraft:
    """The note that a capture will save, once categorization has run."""

    metadata: NoteMetadata
    content: str

    @property
    def title(self) -> str:
        return self.metadata.title


def build_note_metadata(
    categorization: CategorySuggestion,
    meta: dict[str, Any],
) -> NoteMetadata:
    """Turn a categorization result plus ASR metadata into note metadata."""
    generated_title = (getattr(categorization, "title", "") or "").strip()
    title = generated_title or (
        categorization.filename.replace(".md", "").replace("-", " ").title()
    )
    generated_summary = (getattr(categorization, "summary", "") or "").strip()
    return NoteMetadata(
        title=title[:500],
        summary=generated_summary[:1000] or None,
        folder_path=categorization.folder_path,
        tags=categorization.tags,
        confidence=categorization.confidence,
        transcription_duration=meta.get("duration"),
        model_version=meta.get("model"),
        language=meta.get("language"),
    )


class CaptureService:
    """Categorize, save and enrich one transcribed capture."""

    def __init__(
        self,
        storage,  # noqa: ANN001
        categorizer,  # noqa: ANN001
        embeddings,  # noqa: ANN001
        usage_tracking,  # noqa: ANN001
        *,
        budget: RequestBudget,
        endpoint: str,
        on_usage: Callable[[], None] | None = None,
    ) -> None:
        self._storage = storage
        self._categorizer = categorizer
        self._embeddings = embeddings
        self._usage = usage_tracking
        self._budget = budget
        self._endpoint = endpoint
        self._on_usage = on_usage
        self._on_usage = on_usage

    def categorize(self, user_id: str, text: str) -> CategorySuggestion:
        """Categorize the transcript, degrading to the inbox on any failure."""
        if self._budget.remaining() <= _CATEGORIZE_MIN_REMAINING:
            logger.warning(
                "Skipping categorization; request budget exhausted (%.1fs remaining)",
                self._budget.remaining(),
            )
            return fallback_category()

        if not self._usage.reserve_ai_call(user_id, "categorization").allowed:
            # Categorization is optional: save the note in the fallback folder
            # instead of failing the whole capture.
            logger.info("Categorization skipped: AI-call quota exhausted")
            return fallback_category()

        existing_folders = self._existing_folders(user_id)
        call = with_fallback(
            lambda: self._categorizer.categorize(text, existing_folders, return_usage=True),
            fallback=None,
            service="categorizer",
        )
        if call is None:
            self._usage.refund_ai_call(user_id, "categorization")
            return fallback_category()

        if call.usage:
            self._usage.record_usage(
                user_id=user_id,
                service_type="categorization",
                model=call.model,
                prompt_tokens=call.usage.prompt_tokens,
                completion_tokens=call.usage.completion_tokens,
                total_tokens=call.usage.total_tokens,
                latency_ms=call.latency_ms,
                endpoint=self._endpoint,
                count_toward_quota=False,
            )
            if self._on_usage is not None:
                self._on_usage()
        return call.suggestion

    def _existing_folders(self, user_id: str) -> list[str]:
        from .folder_utils import extract_folder_paths

        return extract_folder_paths(self._storage.get_folder_tree(user_id))

    def save_note(
        self,
        *,
        user_id: str,
        text: str,
        meta: dict[str, Any],
        categorization: CategorySuggestion,
        audio_clip_id: str,
    ) -> str:
        """Persist the note and link the audio clip. This is the commit point."""
        metadata = build_note_metadata(categorization, meta)
        return self._storage.save_note(
            user_id=user_id,
            content=text,
            metadata=metadata,
            link_audio_clip_id=audio_clip_id,
            transcript={
                "text": text,
                "language": meta.get("language"),
                "model": meta.get("model"),
                "duration_seconds": meta.get("duration"),
                "confidence": categorization.confidence,
            },
        )

    def enrich(
        self,
        *,
        user_id: str,
        note_id: str,
        text: str,
        meta: dict[str, Any],
        categorization: CategorySuggestion,
    ) -> list[dict]:
        """Best-effort embedding + todo fan-out. Never raises."""
        self._embed(user_id, note_id, text, meta, categorization)
        return self._create_todos(user_id, note_id, text, categorization)

    def _embed(
        self,
        user_id: str,
        note_id: str,
        text: str,
        meta: dict[str, Any],
        categorization: CategorySuggestion,
    ) -> None:
        if self._budget.remaining() <= _EMBED_MIN_REMAINING:
            logger.warning(
                "Skipping embeddings; request budget exhausted (%.1fs remaining)",
                self._budget.remaining(),
            )
            return
        metadata = build_note_metadata(categorization, meta)
        with_fallback(
            lambda: self._embeddings.upsert_for_note(
                storage=self._storage,
                user_id=user_id,
                note_id=note_id,
                title=metadata.title,
                content=text,
                tags=metadata.tags,
                summary=metadata.summary,
                usage_tracking=self._usage,
                endpoint=self._endpoint,
            ),
            fallback=None,
            service="embeddings",
        )

    def _create_todos(
        self,
        user_id: str,
        note_id: str,
        text: str,
        categorization: CategorySuggestion,
    ) -> list[dict]:
        extracted_todos = getattr(categorization, "todos", []) or []
        if not extracted_todos:
            return []

        created: list[dict] = []
        try:
            settings = self._storage.get_user_settings(user_id)
            status = "accepted" if settings.auto_accept_todos else "suggested"
            for extracted in extracted_todos:
                todo = self._storage.create_todo(
                    user_id=user_id,
                    title=extracted.title,
                    note_id=note_id,
                    description=extracted.description,
                    status=status,
                    confidence=extracted.confidence,
                    extraction_context=text[:500] if text else None,
                )
                created.append(todo.model_dump())
        except Exception:
            # Todos are an enhancement; the note is already saved.
            logger.exception("Todo creation failed for note %s", note_id)
        return created
