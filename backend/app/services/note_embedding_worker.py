"""Run the durable note embedding worker with the app's OpenAI credentials."""

import logging
import time

from openai import OpenAIError
from sqlalchemy.exc import SQLAlchemyError

from .embeddings import EmbeddingsService, content_hash, vector_to_json, vector_to_pg_literal
from .storage import NoteStorage
from .storage.embedding_jobs import note_embedding_text

logger = logging.getLogger(__name__)


def _record_embedding_usage(user_id: str, call) -> None:  # noqa: ANN001
    """Embedding spend happens off-request; record it without failing the job."""
    from contextlib import suppress

    from .usage_tracking import UsageTrackingService

    with suppress(Exception):
        UsageTrackingService().record_usage(
            user_id=user_id,
            service_type="embedding",
            model=call.model,
            prompt_tokens=call.usage.prompt_tokens if call.usage else None,
            total_tokens=call.usage.total_tokens if call.usage else None,
            latency_ms=call.latency_ms,
            endpoint="embedding-worker",
            count_toward_quota=False,
        )


def process_note_embedding(storage: NoteStorage, embeddings: EmbeddingsService) -> bool:
    claim = storage.claim_note_embedding_job()
    if claim is None:
        return False
    note = storage.get_note(claim.user_id, claim.note_id)
    text = note_embedding_text(note) if note and note.deleted_at is None else ""
    value = None
    succeeded = True
    if text and content_hash(text) == claim.content_hash:
        existing = storage.get_note_embedding(claim.user_id, claim.note_id, embeddings.model)
        if not existing or existing["content_hash"] != claim.content_hash:
            try:
                call = embeddings.embed_text_with_usage(text)
                vector = call.vector
                _record_embedding_usage(claim.user_id, call)
            except OpenAIError:
                vector = []
            succeeded = bool(vector)
            if succeeded:
                serialize = (
                    vector_to_pg_literal if storage.dialect == "postgresql" else vector_to_json
                )
                value = serialize(vector)

    outcome = storage.finish_note_embedding_job(
        claim.user_id, claim, model=embeddings.model, value=value, succeeded=succeeded
    )
    if outcome == "stored":
        logger.info("Note embedding stored.")
    if outcome == "exhausted":
        logger.error("Note embedding job exhausted retries.")
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    storage = NoteStorage(initialize_sqlite=False)
    embeddings = EmbeddingsService()
    maintenance = (
        ("record cleanup", storage.prune_mcp_records),
        ("revocation audit reconciliation", storage.reconcile_mcp_revocation_audit),
        ("audit history cleanup", storage.prune_mcp_audit_events),
    )
    next_cleanup = 0.0
    try:
        logger.info("Note embedding worker started.")
        while True:
            now = time.monotonic()
            if now >= next_cleanup:
                next_cleanup = now + 60
                try:
                    storage.upsert_heartbeat("note-embedding-worker")
                except SQLAlchemyError:
                    logger.warning("Embedding worker heartbeat is temporarily unavailable.")
                for task, run in maintenance:
                    try:
                        run()
                    except SQLAlchemyError:
                        logger.warning("MCP %s is temporarily unavailable.", task)
            try:
                if not process_note_embedding(storage, embeddings):
                    time.sleep(5)
            except SQLAlchemyError:
                logger.warning("Note embedding storage is temporarily unavailable.")
                time.sleep(5)
    finally:
        storage.engine.dispose()


if __name__ == "__main__":
    main()
