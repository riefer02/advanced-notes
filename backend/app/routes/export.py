"""Full-account data export.

One endpoint returns either a JSON payload or a ZIP containing the JSON, one
Markdown file per note, and (when enabled) the original recordings. Large
accounts are streamed to a temp file, never buffered in RAM.
"""

from __future__ import annotations

import io
import json
import mimetypes
import os
import re
import shutil
import tempfile
import time
import zipfile
from contextlib import suppress
from datetime import UTC, datetime

from flask import Blueprint, Response, g, request, send_file

from ..auth import require_auth
from ..config import Config
from ..lib.clock import utc_today
from ..services import s3_audio
from ..services.container import get_services
from ._helpers import api_error, api_error_from_exception

bp = Blueprint("export", __name__)

_NOTE_VIEWS = ("active", "archived", "trash")
_PAGE_SIZE = 100


def _paginate(fetch_page, page_size: int = _PAGE_SIZE):
    """Yield rows from a limit/offset fetcher until a short page."""
    offset = 0
    while True:
        page = fetch_page(limit=page_size, offset=offset)
        if not page:
            return
        yield from page
        offset += len(page)
        if len(page) < page_size:
            return


def _all_notes(storage, user_id: str) -> list[dict]:
    notes: list[dict] = []
    for view in _NOTE_VIEWS:
        for note in _paginate(
            lambda limit, offset, view=view: storage.list_notes(
                user_id, limit=limit, offset=offset, view=view
            )
        ):
            payload = note.model_dump(mode="json")
            payload["view"] = view
            notes.append(payload)
    return notes


def _all_todos(storage, user_id: str) -> list[dict]:
    return [
        todo.model_dump(mode="json")
        for todo in _paginate(
            lambda limit, offset: storage.list_todos(user_id, limit=limit, offset=offset)
        )
    ]


def _all_meals(storage, user_id: str) -> list[dict]:
    # Meals are date-scoped in storage. A generous range covers every realistic
    # entry while keeping the export read simple.
    return [
        meal.model_dump(mode="json")
        for meal in _paginate(
            lambda limit, offset: storage.list_meals_by_date_range(
                user_id,
                start_date="1900-01-01",
                end_date="2100-12-31",
                limit=limit,
                offset=offset,
            ),
            page_size=500,
        )
    ]


def _all_vinyl(storage, user_id: str) -> list[dict]:
    return [
        record.model_dump(mode="json")
        for record in _paginate(
            lambda limit, offset: storage.list_vinyl_records(user_id, limit=limit, offset=offset)
        )
    ]


def _all_digests(storage, user_id: str) -> list[dict]:
    return [
        digest.model_dump(mode="json")
        for digest in _paginate(
            lambda limit, offset: storage.list_digests(user_id, limit=limit, offset=offset)
        )
    ]


def _all_ask_history(storage, user_id: str) -> list[dict]:
    return [
        item.model_dump(mode="json")
        for item in _paginate(
            lambda limit, offset: storage.list_ask_history(user_id, limit=limit, offset=offset)
        )
    ]


def _build_payload(storage, user_id: str) -> dict:
    profile = storage.get_user_profile(user_id)
    folders = storage.get_folder_tree(user_id)
    settings = storage.get_user_settings(user_id)

    notes = _all_notes(storage, user_id)
    todos = _all_todos(storage, user_id)
    meals = _all_meals(storage, user_id)
    vinyl = _all_vinyl(storage, user_id)
    digests = _all_digests(storage, user_id)
    ask_history = _all_ask_history(storage, user_id)
    audio_clips = storage.list_audio_clips_for_user(user_id)

    return {
        "exported_at": datetime.now(UTC).isoformat(),
        "user_id": user_id,
        "profile": profile.model_dump(mode="json") if profile else None,
        "settings": settings.model_dump(mode="json") if settings else None,
        "folders": folders.model_dump(mode="json") if folders else None,
        "tags": storage.get_all_tags(user_id),
        "counts": {
            "notes": len(notes),
            "todos": len(todos),
            "meals": len(meals),
            "vinyl": len(vinyl),
            "digests": len(digests),
            "ask_history": len(ask_history),
            "audio_clips": len(audio_clips),
        },
        "notes": notes,
        "todos": todos,
        "meals": meals,
        "vinyl": vinyl,
        "digests": digests,
        "ask_history": ask_history,
        "audio_clips": [clip.model_dump(mode="json") for clip in audio_clips],
    }


def _audio_sources(clips) -> tuple[list[tuple[str, str]], int]:  # noqa: ANN001
    """Map ready clips to ``(filename, storage_key)``; return them and the skip count.

    Audio beyond ``MAX_EXPORT_AUDIO_BYTES`` is skipped (and reported in the
    README) so one export cannot fill the worker's disk.
    """
    if not Config.audio_clips_enabled():
        return [], len(clips)

    sources: list[tuple[str, str]] = []
    skipped = 0
    budget = Config.MAX_EXPORT_AUDIO_BYTES
    included_bytes = 0
    for clip in clips:
        if clip.status != "ready" or not clip.storage_key:
            skipped += 1
            continue
        size = int(clip.bytes or 0)
        if included_bytes + size > budget:
            skipped += 1
            continue
        included_bytes += size
        ext = mimetypes.guess_extension(s3_audio.base_mime(clip.mime_type)) or ".bin"
        sources.append((f"audio/{clip.id}{ext}", clip.storage_key))
    return sources, skipped


def _readme_text(payload: dict, skipped_audio: int) -> str:
    readme_lines = [
        "Chisos data export",
        f"Generated: {payload['exported_at']}",
        "",
        "Contents:",
        "- data.json: profile, settings, folders, tags, notes, todos, meals, vinyl,",
        "  digests, Ask history, and audio-clip metadata.",
        "- notes/*.md: one Markdown file per note, including metadata and content.",
        "- audio/*: original recordings when audio clips are enabled and ready.",
        "",
    ]
    if skipped_audio:
        readme_lines.append(
            f"{skipped_audio} audio clip(s) were not included (not ready, "
            "unavailable in storage, or beyond the export size limit)."
        )
        readme_lines.append("")
    readme_lines.append("Note text and transcripts are always included.")
    return "\n".join(readme_lines)


def _write_archive(
    archive: zipfile.ZipFile,
    payload: dict,
    audio_files: list[tuple[str, bytes]] | None = None,
    audio_sources: list[tuple[str, str]] | None = None,
    skipped_audio: int = 0,
) -> int:
    """Write the export into an open archive; return how many clips were skipped.

    Audio is streamed straight from object storage into the archive so the
    whole account never has to fit in memory. ``audio_files`` (bytes) exists
    for small in-memory exports and tests.
    """
    skipped = skipped_audio
    archive.writestr("data.json", json.dumps(payload, ensure_ascii=False, indent=2))
    for note in payload["notes"]:
        filename = f"notes/{_slug(note.get('title') or 'note')}-{note['id'][:8]}.md"
        archive.writestr(filename, _note_markdown(note))

    for filename, data in audio_files or []:
        archive.writestr(filename, data)

    for filename, storage_key in audio_sources or []:
        try:
            body = s3_audio.open_object_stream(storage_key)
        except Exception:  # noqa: BLE001 - one missing object must not fail the export
            skipped += 1
            continue
        try:
            # Streaming writes have an unknown size, so force zip64. Stored (not
            # deflated) because audio is already compressed.
            info = zipfile.ZipInfo(filename=filename, date_time=time.localtime()[:6])
            info.compress_type = zipfile.ZIP_STORED
            with archive.open(info, "w", force_zip64=True) as destination:
                shutil.copyfileobj(body, destination, 1024 * 1024)
        except Exception:  # noqa: BLE001
            skipped += 1
        finally:
            with suppress(Exception):
                body.close()

    archive.writestr("README.txt", _readme_text(payload, skipped))
    return skipped


def _zip_bytes(
    payload: dict,
    audio_files: list[tuple[str, bytes]] | None = None,
    skipped_audio: int = 0,
) -> bytes:
    """Build a small export fully in memory (tests and tiny accounts)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        _write_archive(
            archive,
            payload,
            audio_files=audio_files,
            skipped_audio=skipped_audio,
        )
    buffer.seek(0)
    return buffer.read()


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:60] or "note"


def _note_markdown(note: dict) -> str:
    meta = [
        f"- Created: {note.get('created_at') or ''}",
        f"- Updated: {note.get('updated_at') or ''}",
        f"- Folder: {note.get('folder_path') or ''}",
        f"- Tags: {' '.join(f'#{tag}' for tag in note.get('tags') or [])}",
        f"- Source: {note.get('source') or ''}",
        f"- Status: {note.get('view') or 'active'}",
    ]
    parts = [
        f"# {note.get('title') or 'Untitled note'}",
        "",
        "\n".join(meta),
        "",
        f"> {note['summary']}" if note.get("summary") else None,
        "",
        note.get("content") or "",
        "",
    ]
    return "\n".join(part for part in parts if part is not None)


@bp.get("/export")
@require_auth
def export_account():
    """Download all account data as JSON or a ZIP of JSON + Markdown notes."""
    user_id = g.user_id
    fmt = (request.args.get("format") or "zip").strip().lower()
    if fmt not in {"json", "zip"}:
        return api_error("'format' must be 'json' or 'zip'", 400)

    svc = get_services()
    try:
        payload = _build_payload(svc.storage, user_id)
        stamp = utc_today().isoformat()

        if fmt == "json":
            body = json.dumps(payload, ensure_ascii=False, indent=2)
            return Response(
                body,
                mimetype="application/json",
                headers={
                    "Content-Disposition": f'attachment; filename="chisos-export-{stamp}.json"'
                },
            )

        audio_sources, skipped_audio = _audio_sources(payload["audio_clips"])

        # Stream into a temp file: an account's recordings must never have to
        # fit in the worker's memory (a full-in-memory zip OOMs on ~1 GB of
        # audio and takes the whole worker down with it).
        handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 - closed before ZipFile
            suffix=".zip", delete=False
        )
        path = handle.name
        handle.close()
        try:
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
                _write_archive(
                    archive,
                    payload,
                    audio_sources=audio_sources,
                    skipped_audio=skipped_audio,
                )
        except Exception:
            with suppress(OSError):
                os.unlink(path)
            raise

        try:
            response = send_file(
                path,
                mimetype="application/zip",
                as_attachment=True,
                download_name=f"chisos-export-{stamp}.zip",
            )
        except Exception:
            with suppress(OSError):
                os.unlink(path)
            raise
        response.call_on_close(lambda: os.path.exists(path) and os.unlink(path))
        return response
    except Exception as e:
        return api_error_from_exception(e)
