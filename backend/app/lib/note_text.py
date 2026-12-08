"""Text shaping and hashing for note embeddings.

Pure functions: no storage, no client. Storage code hashing a note must not
have to import the embeddings service to do it.
"""

from __future__ import annotations

import hashlib


def build_note_embedding_text(
    title: str, content: str, tags: list[str], summary: str | None = None
) -> str:
    tags_part = ", ".join(tags or [])
    summary_part = f"Summary: {summary}\n" if summary else ""
    return f"Title: {title}\n{summary_part}Tags: {tags_part}\n\nContent:\n{content}"


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
