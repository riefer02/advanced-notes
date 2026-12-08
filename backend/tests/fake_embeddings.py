"""Test doubles helper: embeddings fakes that report usage.

Production `EmbeddingsService` exposes `embed_text_with_usage()` /
`embed_query_with_usage()` so routes can record tokens and latency. Fakes
implement `embed_text()` / `embed_query()` and inherit this mixin to stay
duck-type compatible without repeating the wrapper in every test module.
"""

from __future__ import annotations

from app.services.embeddings import EmbeddingResult
from app.services.openai_provider import TokenUsage


class EmbeddingUsageFake:
    """Wrap a fake's embed_*() output in an EmbeddingResult."""

    embedding_tokens = 8
    embedding_latency_ms = 3.5

    def embed_text_with_usage(self, text: str) -> EmbeddingResult:
        return EmbeddingResult(
            vector=self.embed_text(text),
            usage=TokenUsage(
                prompt_tokens=self.embedding_tokens,
                total_tokens=self.embedding_tokens,
            ),
            model=getattr(self, "model", "test-embedding-model"),
            latency_ms=self.embedding_latency_ms,
        )

    def embed_query_with_usage(self, question: str) -> EmbeddingResult:
        return EmbeddingResult(
            vector=self.embed_query(question),
            usage=TokenUsage(
                prompt_tokens=self.embedding_tokens,
                total_tokens=self.embedding_tokens,
            ),
            model=getattr(self, "model", "test-embedding-model"),
            latency_ms=self.embedding_latency_ms,
        )
