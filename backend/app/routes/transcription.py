import logging
from contextlib import suppress
from uuid import uuid4

from flask import Blueprint, g, jsonify, request

from ..auth import require_auth
from ..config import Config
from ..services import s3_audio
from ..services.ai_categorizer import CategoryAction, CategorySuggestion
from ..services.container import get_services
from ..services.folder_utils import extract_folder_paths
from ..services.models import NoteMetadata
from ..services.resilience import RequestBudget, require_external, with_fallback
from ._helpers import (
    _AudioTranscriptionError,
    _maybe_send_cost_alert,
    _transcribe_audio_clip,
    api_error,
    api_error_from_exception,
    json_object,
    require_audio_clips,
    require_quota,
)

logger = logging.getLogger(__name__)

bp = Blueprint("transcription", __name__)


def _fallback_category() -> CategorySuggestion:
    """Degraded categorization used when the AI provider is unavailable."""
    from datetime import UTC, datetime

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


@bp.post("/summarize")
@require_auth
@require_quota("ai_calls", reserve_as="summarization")
def summarize_notes():
    """Generate a smart summary digest from recent notes."""
    user_id = g.user_id
    svc = get_services()

    try:
        recent_notes = svc.storage.get_recent_notes(user_id, limit=10)

        if not recent_notes:
            return jsonify(
                {
                    "summary": "No recent notes found to summarize. Record some thoughts first!",
                    "key_themes": [],
                    "action_items": [],
                    "digest_id": None,
                }
            )

        notes_content = [f"Title: {n.title}\nContent: {n.content}" for n in recent_notes]

        summarization_result = require_external(
            lambda: svc.summarizer.summarize(notes_content, return_usage=True),
            service="summarizer",
        )
        digest_result = summarization_result.digest

        if summarization_result.usage:
            svc.usage_tracking.record_usage(
                user_id=user_id,
                service_type="summarization",
                model=summarization_result.model,
                prompt_tokens=summarization_result.usage.prompt_tokens,
                completion_tokens=summarization_result.usage.completion_tokens,
                total_tokens=summarization_result.usage.total_tokens,
                latency_ms=summarization_result.latency_ms,
                endpoint="/api/summarize",
                count_toward_quota=False,
            )
            _maybe_send_cost_alert(svc)

        digest_json = digest_result.model_dump_json()
        digest_id = svc.storage.save_digest(user_id, digest_json)

        return jsonify({**digest_result.model_dump(), "digest_id": digest_id})

    except Exception as e:
        return api_error_from_exception(e)


@bp.post("/transcribe")
@require_auth
@require_audio_clips
@require_quota("transcription")
def transcribe():
    """Transcribe audio and automatically categorize/save to database (user-scoped)."""
    user_id = g.user_id
    svc = get_services()
    budget = RequestBudget(Config.TRANSCRIPTION_REQUEST_BUDGET_SECONDS)

    try:
        text, meta, audio_clip_id, audio_storage_key = _transcribe_audio_clip(
            user_id, svc, "/api/transcribe"
        )
    except _AudioTranscriptionError as e:
        return api_error(str(e), e.status)
    except Exception as e:
        return api_error_from_exception(e)

    note_id: str | None = None
    try:
        cat_result = None
        if budget.remaining() > 20:
            cat_quota = svc.usage_tracking.reserve_ai_call(user_id, "categorization")
            if not cat_quota.allowed:
                # Categorization is optional: save the note with the fallback
                # folder instead of failing the whole capture.
                logger.info("Categorization skipped: AI-call quota exhausted")
            else:
                folder_tree = svc.storage.get_folder_tree(user_id)
                existing_folders = extract_folder_paths(folder_tree)
                cat_result = with_fallback(
                    lambda: svc.categorizer.categorize(
                        text, existing_folders, return_usage=True
                    ),
                    fallback=None,
                    service="categorizer",
                )
                if cat_result is None:
                    svc.usage_tracking.refund_ai_call(user_id, "categorization")
        else:
            # Out of budget: still save the note with a safe fallback category.
            logger.warning(
                "Skipping categorization; request budget exhausted "
                "(%.1fs remaining)",
                budget.remaining(),
            )

        if cat_result is None:
            categorization_result = _fallback_category()
        else:
            categorization_result = cat_result.suggestion
            if cat_result.usage:
                svc.usage_tracking.record_usage(
                    user_id=user_id,
                    service_type="categorization",
                    model=cat_result.model,
                    prompt_tokens=cat_result.usage.prompt_tokens,
                    completion_tokens=cat_result.usage.completion_tokens,
                    total_tokens=cat_result.usage.total_tokens,
                    latency_ms=cat_result.latency_ms,
                    endpoint="/api/transcribe",
                    count_toward_quota=False,
                )
                _maybe_send_cost_alert(svc)

        generated_title = (getattr(categorization_result, "title", "") or "").strip()
        title = generated_title or (
            categorization_result.filename.replace(".md", "").replace("-", " ").title()
        )
        generated_summary = (getattr(categorization_result, "summary", "") or "").strip()

        note_metadata = NoteMetadata(
            title=title[:500],
            summary=generated_summary[:1000] or None,
            folder_path=categorization_result.folder_path,
            tags=categorization_result.tags,
            confidence=categorization_result.confidence,
            transcription_duration=meta.get("duration"),
            model_version=meta.get("model"),
            language=meta.get("language"),
        )

        note_id = svc.storage.save_note(
            user_id=user_id,
            content=text,
            metadata=note_metadata,
            link_audio_clip_id=audio_clip_id,
            transcript={
                "text": text,
                "language": meta.get("language"),
                "model": meta.get("model"),
                "duration_seconds": meta.get("duration"),
                "confidence": categorization_result.confidence,
            },
        )

        # Embeddings are an enhancement: never fail a saved note over them.
        if budget.remaining() > 15:
            with_fallback(
                lambda: svc.embeddings.upsert_for_note(
                    storage=svc.storage,
                    user_id=user_id,
                    note_id=note_id,
                    title=note_metadata.title,
                    content=text,
                    tags=note_metadata.tags,
                    summary=note_metadata.summary,
                    usage_tracking=svc.usage_tracking,
                    endpoint=request.path,
                ),
                fallback=None,
                service="embeddings",
            )
        else:
            logger.warning(
                "Skipping embeddings; request budget exhausted (%.1fs remaining)",
                budget.remaining(),
            )

        created_todos = []
        try:
            extracted_todos = getattr(categorization_result, "todos", []) or []
            if extracted_todos:
                user_settings = svc.storage.get_user_settings(user_id)
                todo_status = "accepted" if user_settings.auto_accept_todos else "suggested"

                for extracted in extracted_todos:
                    todo = svc.storage.create_todo(
                        user_id=user_id,
                        title=extracted.title,
                        note_id=note_id,
                        description=extracted.description,
                        status=todo_status,
                        confidence=extracted.confidence,
                        extraction_context=text[:500] if text else None,
                    )
                    created_todos.append(todo.model_dump())
        except Exception as e:
            print(f"Todo creation failed for note {note_id}: {e}")

        return jsonify(
            {
                "text": text,
                "meta": meta,
                "audio": {
                    "clip_id": audio_clip_id,
                    "storage_key": audio_storage_key,
                },
                "categorization": {
                    "note_id": note_id,
                    "action": categorization_result.action,
                    "title": getattr(categorization_result, "title", ""),
                    "summary": getattr(categorization_result, "summary", ""),
                    "folder_path": categorization_result.folder_path,
                    "filename": categorization_result.filename,
                    "tags": categorization_result.tags,
                    "confidence": categorization_result.confidence,
                    "reasoning": categorization_result.reasoning,
                },
                "todos": created_todos,
            }
        )

    except Exception as e:
        # Only clean up when the note never committed. Once it exists the
        # recording belongs to it and must survive a later enrichment failure.
        if note_id is None:
            with suppress(Exception):
                s3_audio.delete_object(storage_key=audio_storage_key)
            with suppress(Exception):
                svc.storage.mark_audio_clip_failed(user_id, audio_clip_id)
        return api_error_from_exception(e)


# ============================================================================
# AUDIO CLIPS (UPLOAD + PLAYBACK)
# ============================================================================


@bp.post("/audio-clips")
@require_auth
@require_audio_clips
def create_audio_clip_upload():
    """Create a pending audio clip row and return a presigned S3 PUT URL for direct upload."""
    user_id = g.user_id
    svc = get_services()
    data = json_object(required=False)

    mime_type = (data.get("mime_type") or "").strip().lower()
    if not mime_type:
        return api_error("Body field 'mime_type' is required")
    if not mime_type.startswith("audio/"):
        return api_error("Body field 'mime_type' must be an audio type")

    try:
        bytes_value = int(data.get("bytes") or 0)
    except Exception:
        return api_error("Body field 'bytes' must be an integer")
    if bytes_value <= 0:
        return api_error("Body field 'bytes' must be > 0")
    # Presigned PUTs bypass Flask's MAX_CONTENT_LENGTH, so cap them here.
    if bytes_value > Config.MAX_AUDIO_BYTES:
        return api_error("Audio file too large (max 25MB)", 413)

    note_id = data.get("note_id")
    duration_ms = data.get("duration_ms")
    if duration_ms is not None:
        try:
            duration_ms = int(duration_ms)
        except Exception:
            return api_error("Body field 'duration_ms' must be an integer")

    pending_count, pending_bytes = svc.storage.get_pending_audio_usage(user_id)
    if pending_count >= Config.MAX_PENDING_AUDIO_CLIPS:
        return api_error(
            "Too many unfinished audio uploads. Finish or discard one first.", 429
        )
    if pending_bytes + bytes_value > Config.MAX_PENDING_AUDIO_BYTES:
        return api_error(
            "Unfinished audio uploads exceed the storage limit. Finish uploading "
            "or discard the pending recordings.",
            429,
        )

    clip_id = str(uuid4())
    storage_key = s3_audio.object_key_for_clip(
        user_id=user_id, clip_id=clip_id, mime_type=mime_type
    )

    clip = svc.storage.create_audio_clip_pending(
        user_id,
        clip_id=clip_id,
        note_id=note_id,
        mime_type=mime_type,
        bytes=bytes_value,
        duration_ms=duration_ms,
        storage_key=storage_key,
        bucket=None,
    )

    upload = s3_audio.presign_put_object(
        storage_key=storage_key,
        content_type=mime_type,
        expected_bytes=bytes_value,
    )
    return jsonify(
        {
            "clip": clip.model_dump(),
            "upload": {
                "url": upload.url,
                "method": upload.method,
                "headers": upload.headers,
                "storage_key": storage_key,
                "expires_at": upload.expires_at,
            },
        }
    )


@bp.post("/audio-clips/<clip_id>/complete")
@require_auth
@require_audio_clips
def complete_audio_clip_upload(clip_id: str):
    """Mark a pending clip as ready after the client successfully PUTs to S3."""
    user_id = g.user_id
    svc = get_services()

    clip = svc.storage.get_audio_clip(user_id, clip_id)
    if not clip:
        return api_error("Audio clip not found", 404)

    if clip.status == "ready":
        return jsonify({"clip": clip.model_dump()})

    try:
        head = s3_audio.head_object(storage_key=clip.storage_key)
    except Exception:
        return api_error("Audio upload not found", 409)

    if int(head.content_length or 0) != int(clip.bytes or 0):
        return api_error("Uploaded audio size does not match expected bytes", 409)

    expected = s3_audio.base_mime(clip.mime_type)
    actual = s3_audio.base_mime(head.content_type or "")
    if expected and actual and expected != actual:
        return api_error("Uploaded audio content-type does not match expected mime_type", 409)

    updated = svc.storage.mark_audio_clip_ready(user_id, clip_id)
    if not updated:
        return api_error("Audio clip not found", 404)
    return jsonify({"clip": updated.model_dump()})


@bp.get("/audio-clips/<clip_id>/playback")
@require_auth
@require_audio_clips
def get_audio_clip_playback(clip_id: str):
    """Return a presigned GET URL for playback."""
    user_id = g.user_id
    svc = get_services()

    clip = svc.storage.get_audio_clip(user_id, clip_id)
    if not clip:
        return api_error("Audio clip not found", 404)
    if clip.status != "ready":
        return api_error("Audio clip is not ready", 409)

    dl = s3_audio.presign_get_object(storage_key=clip.storage_key)
    return jsonify({"url": dl.url, "expires_at": dl.expires_at})


@bp.delete("/audio-clips/<clip_id>")
@require_auth
@require_audio_clips
def delete_audio_clip(clip_id: str):
    """Delete audio clip metadata row + best-effort delete the S3 object."""
    user_id = g.user_id
    svc = get_services()

    clip = svc.storage.get_audio_clip(user_id, clip_id)
    if not clip:
        return api_error("Audio clip not found", 404)

    warning = None
    try:
        s3_audio.delete_object(storage_key=clip.storage_key)
    except Exception as e:
        logger.warning("Failed to delete audio object %s: %s", clip_id, e)
        warning = "Failed to delete audio object from storage"

    success = svc.storage.delete_audio_clip(user_id, clip_id)
    if not success:
        return api_error("Audio clip not found", 404)
    payload = {"success": True}
    if warning:
        payload["warning"] = warning
    return jsonify(payload)


@bp.get("/notes/<note_id>/audio")
@require_auth
@require_audio_clips
def get_primary_audio_clip_for_note(note_id: str):
    """Convenience endpoint: return the note's primary audio clip + playback URL."""
    user_id = g.user_id
    svc = get_services()

    clip = svc.storage.get_primary_audio_clip_for_note(user_id, note_id)
    if not clip:
        return api_error("Audio clip not found", 404)

    dl = s3_audio.presign_get_object(storage_key=clip.storage_key)
    return jsonify(
        {"clip": clip.model_dump(), "playback": {"url": dl.url, "expires_at": dl.expires_at}}
    )
