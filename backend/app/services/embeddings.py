"""
Embeddings utilities for semantic search over notes.

- Uses OpenAI embeddings to generate vectors.
- Stores vectors in DB (SQLite: JSON/text; Postgres: pgvector).
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from contextlib import suppress
from dataclasses import dataclass

from openai import OpenAI

from .openai_provider import TokenUsage, build_openai_client, embedding_model


@dataclass(frozen=True)
class EmbeddingResult:
    """One embedding call: vector plus what it cost and how long it took."""

    vector: list[float]
    usage: TokenUsage | None
    model: str
    latency_ms: float


def build_note_embedding_text(
    title: str, content: str, tags: list[str], summary: str | None = None
) -> str:
    tags_part = ", ".join(tags or [])
    summary_part = f"Summary: {summary}\n" if summary else ""
    return (
        f"Title: {title}\n{summary_part}Tags: {tags_part}\n\nContent:\n{content}"
    )


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def normalize_similarity(sim: float) -> float:
    # cosine similarity in [-1, 1] -> [0, 1]
    return max(0.0, min((sim + 1.0) / 2.0, 1.0))


def vector_to_pg_literal(vec: list[float]) -> str:
    # pgvector accepts '[1,2,3]' style literals
    return "[" + ",".join(f"{v:.8f}" for v in vec) + "]"


def vector_to_json(vec: list[float]) -> str:
    return json.dumps(vec)


def vector_from_json(value: str) -> list[float]:
    try:
        parsed = json.loads(value)
        if isinstance(parsed, list):
            return [float(x) for x in parsed]
        return []
    except Exception:
        return []


class EmbeddingsService:
    """
    Service for generating and managing text embeddings using OpenAI.

    Provides methods for embedding text content and upserting note embeddings
    for semantic search capabilities.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        client: OpenAI | None = None,
    ):
        """
        Initialize the embeddings service.

        Args:
            api_key: OpenAI API key. If None, reads from OPENAI_API_KEY env var.
            model: Embedding model to use (default: text-embedding-3-small).
            client: Optional pre-configured OpenAI client.
        """
        self.client = client or build_openai_client(api_key)
        self.model = model or embedding_model()

    def embed_text(self, text: str) -> list[float]:
        """
        Generate embedding vector for the given text.

        Args:
            text: The text to embed.

        Returns:
            List of floats representing the embedding vector.

        Raises:
            OpenAIError: If the API call fails.
        """
        return self.embed_text_with_usage(text).vector

    def embed_text_with_usage(self, text: str) -> EmbeddingResult:
        """Embed text and report tokens/latency for usage accounting."""
        if not text or not text.strip():
            return EmbeddingResult(vector=[], usage=None, model=self.model, latency_ms=0.0)

        started = time.perf_counter()
        resp = self.client.embeddings.create(model=self.model, input=text)
        latency_ms = (time.perf_counter() - started) * 1000
        return EmbeddingResult(
            vector=list(resp.data[0].embedding),
            usage=TokenUsage.from_completion(resp),
            model=self.model,
            latency_ms=latency_ms,
        )

    def embed_query(self, question: str) -> list[float]:
        """
        Generate embedding vector for a search query.

        Args:
            question: The search query to embed.

        Returns:
            List of floats representing the embedding vector.
        """
        return self.embed_text(question)

    def embed_query_with_usage(self, question: str) -> EmbeddingResult:
        """Embed a query and report tokens/latency for usage accounting."""
        return self.embed_text_with_usage(question)

    def upsert_for_note(
        self,
        storage,  # NoteStorage - avoid circular import
        user_id: str,
        note_id: str,
        title: str,
        content: str,
        tags: list[str] | None = None,
        summary: str | None = None,
        usage_tracking=None,  # UsageTrackingService - avoid circular import
        endpoint: str | None = None,
    ) -> bool:
        """
        Generate and upsert embedding for a note.

        This is a convenience method that combines building the embedding text,
        generating the embedding, and upserting to storage in one call.

        Args:
            storage: NoteStorage instance for database operations.
            user_id: The user ID who owns the note.
            note_id: The note ID to create embedding for.
            title: Note title.
            content: Note content.
            tags: Optional list of tags.
            summary: Optional short AI summary.

        Returns:
            True if embedding was successfully upserted, False if embedding failed.
        """
        try:
            embedding_text = build_note_embedding_text(
                title=title,
                content=content,
                tags=tags or [],
                summary=summary,
            )
            h = content_hash(embedding_text)

            # Re-embedding unchanged content wastes money and adds latency.
            existing = storage.get_note_embedding(
                user_id=user_id,
                note_id=note_id,
                embedding_model=self.model,
            )
            if existing and existing.get("content_hash") == h:
                return True

            call = self.embed_text_with_usage(embedding_text)
            vec = call.vector

            if usage_tracking is not None:
                # Usage accounting must never break note saving.
                with suppress(Exception):
                    usage_tracking.record_usage(
                        user_id=user_id,
                        service_type="embedding",
                        model=call.model,
                        prompt_tokens=call.usage.prompt_tokens if call.usage else None,
                        total_tokens=call.usage.total_tokens if call.usage else None,
                        latency_ms=call.latency_ms,
                        endpoint=endpoint,
                        count_toward_quota=False,
                    )

            if not vec:
                return False

            # Format embedding value based on database dialect
            if storage.dialect == "postgresql":
                emb_value = vector_to_pg_literal(vec)
            else:
                emb_value = vector_to_json(vec)

            storage.upsert_note_embedding(
                user_id=user_id,
                note_id=note_id,
                embedding_model=self.model,
                content_hash=h,
                embedding_value=emb_value,
            )
            return True
        except Exception as e:
            print(f"Embedding upsert failed for note {note_id}: {e}")
            return False
