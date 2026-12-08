"""Full-account data export endpoint.

Payload assembly and ZIP streaming live in `services.export_service`; this
module authenticates, validates the format and hands the file to Flask.
"""

from __future__ import annotations

from flask import Blueprint, Response, g, request, send_file

from ..auth import require_auth
from ..services.container import get_services
from ..services.export_service import (
    audio_sources,
    build_payload,
    export_json,
    export_stamp,
    write_zip,
)
from ._helpers import api_error, api_error_from_exception

bp = Blueprint("export", __name__)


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
        payload = build_payload(svc.storage, user_id)

        if fmt == "json":
            return Response(
                export_json(payload),
                mimetype="application/json",
                headers={
                    "Content-Disposition": (
                        f'attachment; filename="chisos-export-{export_stamp()}.json"'
                    )
                },
            )

        audio_sources_, skipped_audio = audio_sources(payload["audio_clips"])
        archive = write_zip(
            payload,
            audio_sources=audio_sources_,
            skipped_audio=skipped_audio,
        )

        try:
            response = send_file(
                archive.path,
                mimetype=archive.mimetype,
                as_attachment=True,
                download_name=archive.filename,
            )
        except Exception:
            archive.cleanup()
            raise
        response.call_on_close(archive.cleanup)
        return response
    except Exception as e:
        return api_error_from_exception(e)
