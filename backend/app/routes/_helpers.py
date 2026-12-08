"""
Shared helpers for API routes.

Contains utility functions, decorators, and the shared audio transcription
lifecycle used across route modules.
"""

import logging
import re
import traceback
from contextlib import suppress
from datetime import UTC, datetime
from functools import wraps
from typing import TypeVar
from uuid import uuid4

from flask import g, jsonify, request
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from ..asr import transcribe_bytes
from ..config import Config
from ..errors import RequestValidationError
from ..services import prompts, s3_audio
from ..services.container import get_services
from ..services.prompts import get_prompt
from ..services.rate_limit import InFlightLimiter
from ..services.resilience import ExternalServiceError

logger = logging.getLogger(__name__)
# Dedup state for cost alerts — resets on deploy (acceptable for personal project)
_cost_alert_sent_for_month: str | None = None

# Accept only a bounded, log-safe inbound request id; otherwise generate one.
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{8,64}$")
_ERROR_BUCKET_SECONDS = 600


def _route_template() -> str:
    """Route pattern (e.g. /notes/<note_id>) instead of the raw path."""
    rule = request.url_rule
    return rule.rule if rule is not None else request.path


def _safe_request_id() -> str:
    existing = getattr(g, "request_id", None)
    if existing:
        return existing
    candidate = (request.headers.get("X-Request-ID") or "").strip()
    return candidate if _REQUEST_ID_RE.match(candidate) else str(uuid4())


def _error_bucket() -> int:
    return int(datetime.now(UTC).timestamp() // _ERROR_BUCKET_SECONDS)


def _maybe_send_cost_alert(svc) -> None:  # noqa: ANN001
    """Send a cost threshold alert if monthly spend exceeds the configured limit."""
    global _cost_alert_sent_for_month  # noqa: PLW0603

    threshold = Config.MONTHLY_COST_ALERT_THRESHOLD_USD
    if threshold <= 0:
        return

    now = datetime.now(UTC)
    current_month = now.strftime("%Y-%m")
    if _cost_alert_sent_for_month == current_month:
        return

    try:
        cost = svc.usage_tracking.get_monthly_aggregate_cost()
        if cost >= threshold:
            svc.email.send_cost_threshold_alert(
                current_cost=cost,
                threshold=threshold,
                period=current_month,
            )
            _cost_alert_sent_for_month = current_month
    except Exception:
        logger.debug("Cost alert check failed", exc_info=True)


# ============================================================================
# ROUTE UTILITIES
# ============================================================================


def api_error(
    message: str,
    status: int = 400,
    headers: dict | None = None,
):
    """Return a standardized JSON error response."""
    response = jsonify({"error": message})
    if headers:
        return response, status, headers
    return response, status


_TModel = TypeVar("_TModel", bound=BaseModel)


def json_object(*, required: bool = True) -> dict:
    """Return the request's JSON body, guaranteed to be an object.

    `request.get_json(silent=True)` returns *any* JSON value: a list, string or
    number. Calling `.get()` on those raises `AttributeError`, which surfaces as
    a 500 (and, on the public report endpoint, emails an admin alert). Validate
    the shape once here and return a 400 instead.

    `required=False` treats a missing body as `{}`, matching the previous
    `or {}` behaviour without accepting non-object bodies.
    """
    data = request.get_json(silent=True)
    if data is None:
        if required:
            raise RequestValidationError("Request body must be a JSON object")
        return {}
    if not isinstance(data, dict):
        raise RequestValidationError("Request body must be a JSON object")
    return data


def parse_json(model: type[_TModel], *, required: bool = True) -> _TModel:
    """Validate the JSON body against a pydantic request model.

    Validation failures become a 400 with per-field detail, never a 500.
    """
    data = json_object(required=required)
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        details = exc.errors(include_url=False, include_input=False)
        fields = ", ".join(
            ".".join(str(part) for part in error["loc"]) or "body" for error in details
        )
        raise RequestValidationError(f"Invalid request body: {fields}") from exc


def api_error_from_exception(
    exc: Exception,
    *,
    status: int = 500,
    message: str = "Internal server error",
) -> tuple[dict, int]:
    """Log an exception server-side and return a client-safe error response.

    Exception text must never reach the client: it leaks SQL, filesystem
    paths, and upstream provider details.
    """
    if isinstance(exc, RequestValidationError):
        # A malformed body is a client error, not a server bug. Re-raise so the
        # app-level handler renders it as a JSON 400 (with field details) even
        # though most routes wrap their body parsing in `except Exception`.
        raise exc

    if isinstance(exc, ExternalServiceError):
        # A provider outage is not our bug: report it as unavailable, with a
        # safe message that does not include the upstream error.
        route = _route_template()
        logger.warning(
            "External service unavailable on %s %s: %s",
            request.method,
            request.path,
            exc.service,
        )
        # Record it for the digest without emailing one alert per request.
        with suppress(Exception):
            get_services().storage.record_ops_event(
                fingerprint=f"{request.method}:{route}:{type(exc).__name__}:{_error_bucket()}",
                status=503,
                error_type=type(exc).__name__,
                message=f"External service unavailable: {exc.service}",
                method=request.method,
                route=route,
                path=request.path,
                user_id=getattr(g, "user_id", None),
                request_id=_safe_request_id(),
                environment=Config.environment_name(),
                release=Config.release_sha(),
            )
        return api_error(exc.message, 503)

    report_server_error(exc, status=status)
    return api_error(message, status)


def report_server_error(exc: Exception, *, status: int = 500) -> None:
    """Log a server error, persist an ops event, and queue an admin alert.

    Called both from caught route errors and the Flask 500 handler, so the
    errors we actually handle are not invisible to the admin.
    """
    route = _route_template()
    request_id = _safe_request_id()
    diagnostic = exc
    cause: BaseException | None = exc
    seen: set[int] = set()
    while cause is not None and id(cause) not in seen:
        if isinstance(cause, SQLAlchemyError):
            # Drivers can include row values even when SQLAlchemy hides bind parameters.
            diagnostic = RuntimeError(f"Database operation failed ({type(cause).__name__}).")
            break
        seen.add(id(cause))
        cause = cause.__cause__ or cause.__context__

    error_message = str(diagnostic)
    exc_info = (type(diagnostic), diagnostic, exc.__traceback__)
    traceback_text = "".join(traceback.format_exception(*exc_info))

    logger.error(
        "Server error on %s %s [request_id=%s]",
        request.method,
        request.path,
        request_id,
        exc_info=exc_info,
    )

    # The database is the durable, queryable record. If it is down this fails
    # too, which is exactly why the email outbox is a separate fallback.
    with suppress(Exception):
        get_services().storage.record_ops_event(
            fingerprint=f"{request.method}:{route}:{type(exc).__name__}:{_error_bucket()}",
            status=status,
            error_type=type(exc).__name__,
            message=error_message,
            traceback_text=traceback_text,
            method=request.method,
            route=route,
            path=request.path,
            user_id=getattr(g, "user_id", None),
            request_id=request_id,
            environment=Config.environment_name(),
            release=Config.release_sha(),
        )

    try:
        get_services().email.send_error_notification(
            error_type=type(exc).__name__,
            error_message=error_message,
            traceback_text=traceback_text,
            method=request.method,
            path=request.path,
            dedupe_path=route,
            status=status,
            user_id=getattr(g, "user_id", None),
            request_id=request_id,
        )
    except Exception as alert_error:  # noqa: BLE001 - reporting must never mask the original error
        logger.error("Failed to queue server error notification (%s)", type(alert_error).__name__)


def require_admin(f):
    """Require an authenticated Clerk user listed in ADMIN_USER_IDS."""

    @wraps(f)
    def decorated(*args, **kwargs):
        user_id = getattr(g, "user_id", None)
        if not user_id or user_id not in Config.admin_user_ids():
            return api_error("Forbidden", 403)
        return f(*args, **kwargs)

    return decorated


def parse_pagination(default_limit: int = 50, max_limit: int = 100) -> tuple[int, int]:
    """Parse limit and offset from query parameters with bounds checking."""
    try:
        limit = int(request.args.get("limit", default_limit))
    except (ValueError, TypeError):
        limit = default_limit
    try:
        offset = int(request.args.get("offset", 0))
    except (ValueError, TypeError):
        offset = 0

    limit = max(1, min(limit, max_limit))
    offset = max(0, offset)
    return limit, offset


def require_audio_clips(f):
    """Decorator that ensures audio clips feature is enabled."""

    @wraps(f)
    def decorated(*args, **kwargs):
        if not Config.audio_clips_enabled():
            return api_error(
                "Audio clips are disabled. Set AUDIO_CLIPS_ENABLED=true to enable.", 501
            )
        return f(*args, **kwargs)

    return decorated


# One guard per service family; keyed by user at request time. Per process,
# which is the same granularity as the in-process rate limiter above.
_ai_inflight = InFlightLimiter(Config.MAX_CONCURRENT_AI_CALLS)


def _response_status(result) -> int:  # noqa: ANN001
    """Best-effort HTTP status for a view return value (int status only)."""
    if isinstance(result, tuple):
        for part in result[1:]:
            if isinstance(part, int):
                return part
    return 200


def quota_exceeded_response(quota_check) -> tuple:  # noqa: ANN001
    """Standard 429 body for an exhausted quota (shared with route-level gates)."""
    return (
        jsonify(
            {
                "error": "Monthly quota exceeded",
                "quota": {
                    "service": quota_check.service_type,
                    "used": quota_check.used,
                    "limit": quota_check.limit,
                    "unit": quota_check.unit,
                    "resets_at": quota_check.resets_at.isoformat(),
                },
            }
        ),
        429,
    )


# Reservations held for the current request, keyed by service type. Stored on
# ``g`` so the decorator that charged and the code that recorded the real usage
# cannot drift (and so a route that returns early still releases the deposit).
_QUOTA_BOOK_ATTR = "_quota_reserved"


def _quota_book() -> dict[str, float]:
    return getattr(g, _QUOTA_BOOK_ATTR, {})


def _set_reserved(service_type: str, units: float) -> None:
    book = dict(_quota_book())
    book[service_type] = units
    setattr(g, _QUOTA_BOOK_ATTR, book)


def release_quota_deposit(svc, user_id: str, service_type: str = "transcription") -> None:
    """Release a held deposit exactly once for this request (idempotent)."""
    book = dict(_quota_book())
    units = book.pop(service_type, 0.0)
    setattr(g, _QUOTA_BOOK_ATTR, book)
    if units:
        with suppress(Exception):
            svc.usage_tracking.adjust_transcription_minutes(user_id, -units)


def require_quota(service_type: str, *, reserve_as: str | None = None):
    """Decorator that enforces quota before allowing the request.

    ``reserve_as`` names the concrete service type to charge *before* the
    provider call runs (charge-first). Transcription has no ``reserve_as``: its
    billable duration is only known after the provider responds, so the
    decorator charges a one-minute deposit that the request releases once the
    real usage is recorded (see ``_transcribe_audio_clip``).

    Also caps how many paid calls one user can have in flight at once.
    """

    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            user_id = g.user_id
            svc = get_services()

            slot = f"{user_id}:{service_type}"
            if not _ai_inflight.try_acquire(slot):
                return api_error(
                    "Another AI request is already running. Wait for it to finish.",
                    429,
                    {"Retry-After": "5"},
                )

            reserved = False
            try:
                if reserve_as:
                    quota_check = svc.usage_tracking.reserve_ai_call(
                        user_id, reserve_as
                    )
                elif service_type == "transcription":
                    quota_check = svc.usage_tracking.reserve_transcription_minutes(
                        user_id, 1.0
                    )
                    if quota_check.allowed:
                        _set_reserved("transcription", 1.0)
                else:
                    quota_check = svc.usage_tracking.check_quota(
                        user_id, service_type
                    )

                if not quota_check.allowed:
                    return quota_exceeded_response(quota_check)

                reserved = reserve_as is not None
                try:
                    result = f(*args, **kwargs)
                except Exception:
                    if reserved:
                        svc.usage_tracking.refund_ai_call(user_id, reserve_as)
                    raise

                # Routes translate provider failures into 503 tuples instead of
                # raising; do not charge the user for those.
                if reserved and _response_status(result) >= 400:
                    svc.usage_tracking.refund_ai_call(user_id, reserve_as)

                return result
            finally:
                # The deposit is released here, not in the route: a route that
                # returns early (403, 400) must not leave a minute charged.
                release_quota_deposit(svc, user_id)
                _ai_inflight.release(slot)

        return decorated

    return decorator


def resolve_target_user(
    resource_type: str, min_permission: str = "view", param_name: str = "owner"
) -> str | tuple[dict, int]:
    """Return the target user_id for a request, or an error response tuple.

    If no owner param, returns g.user_id (backward-compatible).
    If owner param provided, verifies accepted share with min_permission.
    Returns (error_dict, 403) on access denied — caller must check with isinstance.
    """
    owner = request.args.get(param_name)
    if not owner or owner == g.user_id:
        return g.user_id
    svc = get_services()
    if not svc.storage.has_access(g.user_id, owner, resource_type, min_permission):
        return api_error("Not authorized to access this resource", 403)
    return owner


# ============================================================================
# TRANSCRIPTION HELPERS
# ============================================================================


class _AudioTranscriptionError(Exception):
    """Raised by _transcribe_audio_clip for errors that should return an HTTP response."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _transcribe_audio_clip(
    user_id: str,
    svc,  # noqa: ANN001
    endpoint: str,
) -> tuple[str, dict, str, str]:
    """Shared audio upload + transcription lifecycle.

    Handles: request parsing, pending clip creation, S3 upload,
    transcription, error cleanup, usage recording, marking clip ready.

    Returns:
        (transcription_text, meta, audio_clip_id, audio_storage_key)

    Raises:
        _AudioTranscriptionError: For validation/format errors (caller converts to api_error).
    """
    from uuid import uuid4

    # Reject oversized bodies before buffering when the server reports a length.
    declared_length = request.content_length
    if declared_length is not None and declared_length > Config.MAX_CONTENT_LENGTH:
        raise _AudioTranscriptionError("Audio file too large (max 25MB)", 413)

    content_type = None
    if "file" in request.files:
        file = request.files["file"]
        # Bound the read so a lying/absent Content-Length cannot exhaust memory.
        data = file.read(Config.MAX_AUDIO_BYTES + 1)
        content_type = file.content_type
    else:
        data = request.get_data()
        content_type = request.content_type

    if len(data) > Config.MAX_AUDIO_BYTES:
        raise _AudioTranscriptionError("Audio file too large (max 25MB)", 413)

    if not data:
        raise _AudioTranscriptionError("No audio data provided", 400)

    audio_clip_id = str(uuid4())
    resolved_mime = content_type or "application/octet-stream"
    audio_storage_key = s3_audio.object_key_for_clip(
        user_id=user_id,
        clip_id=audio_clip_id,
        mime_type=resolved_mime,
    )

    svc.storage.create_audio_clip_pending(
        user_id,
        clip_id=audio_clip_id,
        note_id=None,
        mime_type=resolved_mime,
        bytes=len(data),
        duration_ms=None,
        storage_key=audio_storage_key,
        bucket=None,
    )

    try:
        s3_audio.put_object_bytes(
            storage_key=audio_storage_key,
            content_type=resolved_mime,
            data=data,
        )
    except Exception:
        svc.storage.mark_audio_clip_failed(user_id, audio_clip_id)
        raise

    keywords: list[str] = []
    languages: list[str] = []
    with suppress(Exception):
        keywords = list(svc.storage.get_all_tags(user_id))[:40]
    with suppress(Exception):
        languages = list(svc.storage.get_user_settings(user_id).transcription_languages)

    prompt = None
    if keywords:
        prompt = get_prompt(prompts.TRANSCRIPTION_HINT, tags=", ".join(keywords[:12]))

    try:
        text, meta = transcribe_bytes(
            data,
            content_type,
            prompt=prompt,
            keywords=keywords,
            languages=languages,
        )
    except ValueError as e:
        with suppress(Exception):
            s3_audio.delete_object(storage_key=audio_storage_key)
        svc.storage.mark_audio_clip_failed(user_id, audio_clip_id)
        raise _AudioTranscriptionError(str(e), 400) from e
    except Exception as e:
        error_msg = str(e)
        if "corrupted" in error_msg.lower() or "unsupported" in error_msg.lower():
            with suppress(Exception):
                s3_audio.delete_object(storage_key=audio_storage_key)
            svc.storage.mark_audio_clip_failed(user_id, audio_clip_id)
            raise _AudioTranscriptionError(
                "Audio format not supported or corrupted. Please try recording again.",
                400,
            ) from e
        with suppress(Exception):
            s3_audio.delete_object(storage_key=audio_storage_key)
        svc.storage.mark_audio_clip_failed(user_id, audio_clip_id)
        # Provider/network failure, not a client error: map to 503 upstream.
        raise ExternalServiceError("Transcription service") from e

    audio_duration = meta.get("duration")
    if audio_duration is None:
        # Some transcription models return no billed duration. Skipping the
        # usage record here used to make the transcription quota unreachable
        # (free, unlimited ASR). Charge the smallest defensible amount instead.
        logger.warning(
            "Transcription returned no duration; charging a 1-minute minimum",
        )
        audio_duration = 60.0

    try:
        svc.usage_tracking.record_usage(
            user_id=user_id,
            service_type="transcription",
            model=meta.get("model") or Config.TRANSCRIBE_MODEL,
            audio_seconds=float(audio_duration),
            endpoint=endpoint,
        )
        _maybe_send_cost_alert(svc)
    except Exception:  # noqa: BLE001 - usage tracking must not fail the note
        logger.exception("Failed to record transcription usage")

    duration_ms = None
    try:
        dur = meta.get("duration")
        if dur is not None:
            duration_ms = int(float(dur) * 1000.0)
    except Exception:
        duration_ms = None

    svc.storage.mark_audio_clip_ready(
        user_id,
        audio_clip_id,
        note_id=None,
        duration_ms=duration_ms,
    )

    return text, meta, audio_clip_id, audio_storage_key
