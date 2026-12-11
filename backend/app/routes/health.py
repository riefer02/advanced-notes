
from datetime import UTC

from flask import Blueprint, current_app, jsonify

from ..config import Config
from ..lib.clock import utc_now

bp = Blueprint("health", __name__)

_EMBEDDING_WORKER = "note-embedding-worker"


def _age_seconds(value) -> int | None:  # noqa: ANN001 - storage returns naive UTC
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(UTC).replace(tzinfo=None)
    return max(0, int((utc_now() - value).total_seconds()))


def _mcp_components(storage) -> tuple[bool, dict]:  # noqa: ANN001
    """Queue and revocation health for the hosted MCP pilot.

    Each signal fails independently so the response names the broken component
    instead of collapsing every storage error into one bucket. Values are
    counts and ages only, never note content or identifiers.
    """
    healthy = True
    components: dict = {}

    try:
        worker_age = _age_seconds(storage.get_heartbeat(_EMBEDDING_WORKER))
        if worker_age is None:
            worker_status = "missing"
        elif worker_age > Config.OPS_MCP_EMBEDDING_WORKER_STALE_SECONDS:
            worker_status = "stale"
        else:
            worker_status = "ok"
    except Exception:  # noqa: BLE001 - one broken signal must not hide the rest
        worker_age, worker_status = None, "unknown"
    healthy = healthy and worker_status == "ok"
    components["embedding_worker"] = {
        "status": worker_status,
        "heartbeat_age_seconds": worker_age,
        "stale_after_seconds": Config.OPS_MCP_EMBEDDING_WORKER_STALE_SECONDS,
    }

    try:
        backlog = storage.get_note_embedding_backlog()
        oldest_age = backlog.get("oldest_pending_age_seconds")
        if backlog.get("exhausted", 0) > 0:
            backlog_status = "failed"
        elif oldest_age is not None and oldest_age > Config.OPS_MCP_EMBEDDING_BACKLOG_SECONDS:
            backlog_status = "stale"
        else:
            backlog_status = "ok"
    except Exception:  # noqa: BLE001
        backlog = {
            "pending": None,
            "exhausted": None,
            "oldest_pending_at": None,
            "oldest_pending_age_seconds": None,
        }
        backlog_status = "unknown"
    healthy = healthy and backlog_status == "ok"
    components["embedding_backlog"] = {
        "status": backlog_status,
        "stale_after_seconds": Config.OPS_MCP_EMBEDDING_BACKLOG_SECONDS,
        **backlog,
    }

    try:
        pending, oldest = storage.get_mcp_revocation_backlog()
        revocation_age = _age_seconds(oldest)
        over_count = pending > Config.OPS_MCP_REVOCATION_BACKLOG_COUNT
        over_age = (
            revocation_age is not None
            and revocation_age > Config.OPS_MCP_REVOCATION_BACKLOG_SECONDS
        )
        revocation_status = "stale" if over_count or over_age else "ok"
    except Exception:  # noqa: BLE001
        pending, revocation_age, revocation_status = None, None, "unknown"
    healthy = healthy and revocation_status == "ok"
    components["revocations"] = {
        "status": revocation_status,
        "pending": pending,
        "oldest_pending_age_seconds": revocation_age,
        "max_pending": Config.OPS_MCP_REVOCATION_BACKLOG_COUNT,
        "stale_after_seconds": Config.OPS_MCP_REVOCATION_BACKLOG_SECONDS,
    }
    return healthy, components


@bp.get("/health")
def health():
    """Cheap liveness check (used by the platform)."""
    return jsonify({"status": "ok"})


@bp.get("/health/mcp")
def mcp_readiness():
    """Readiness for the MCP pilot's worker, embedding queue, and audit backlog.

    Unauthenticated by design, for an external uptime monitor. It exposes
    counts and ages only; note text, credentials, and user identifiers never
    appear here. Returns 200 when every signal is within bounds, 503 otherwise.
    """
    if not Config.mcp_configured():
        return jsonify({"status": "ok", "enabled": False}), 200

    svc = current_app.extensions.get("services")
    if svc is None:
        return (
            jsonify(
                {
                    "status": "unavailable",
                    "enabled": True,
                    "components": {"services": {"status": "missing"}},
                }
            ),
            503,
        )

    try:
        db_ok = bool(svc.storage.ping())
    except Exception:  # noqa: BLE001 - a probe must never raise
        db_ok = False
    if not db_ok:
        return (
            jsonify(
                {
                    "status": "unavailable",
                    "enabled": True,
                    "components": {"database": {"status": "down"}},
                }
            ),
            503,
        )
    healthy, components = _mcp_components(svc.storage)

    return (
        jsonify(
            {
                "status": "ok" if healthy else "degraded",
                "enabled": True,
                "environment": Config.environment_name(),
                "release": Config.release_sha(),
                "components": components,
            }
        ),
        200 if healthy else 503,
    )


@bp.get("/health/ready")
def readiness():
    """Readiness check for an external uptime monitor.

    Verifies the database, the admin-notification outbox, and (in
    production-like environments) the email worker heartbeat. Never includes
    credentials or user data.
    """
    svc = current_app.extensions.get("services")
    if svc is None:
        return (
            jsonify(
                {
                    "status": "unavailable",
                    "components": {"services": {"status": "missing"}},
                }
            ),
            503,
        )

    components: dict = {}
    db_ok = False
    try:
        db_ok = bool(svc.storage.ping())
    except Exception:  # noqa: BLE001 - readiness must not raise
        db_ok = False
    components["database"] = {"status": "ok" if db_ok else "down"}

    outbox_status = "unknown"
    worker_status = "unknown"
    if db_ok:
        try:
            outbox = svc.storage.get_outbox_stats()
            oldest = outbox.get("oldest_pending_age_seconds")
            counts = outbox.get("counts", {})
            failed = int(counts.get("failed", 0) or 0)
            if failed > 0:
                outbox_status = "failed"
            elif oldest is not None and oldest > Config.OPS_OUTBOX_STALE_SECONDS:
                outbox_status = "stale"
            else:
                outbox_status = "ok"
            components["outbox"] = {
                "status": outbox_status,
                "oldest_pending_age_seconds": oldest,
                "failed": failed,
                "counts": counts,
            }
        except Exception:  # noqa: BLE001
            outbox_status = "unknown"
            components["outbox"] = {"status": "unknown"}

        try:
            last_seen = svc.storage.get_heartbeat("email-outbox")
            if last_seen is None:
                worker_status = "missing"
                worker_age = None
            else:
                worker_age = max(0, int((utc_now() - last_seen).total_seconds()))
                worker_status = "ok" if worker_age <= Config.OPS_WORKER_STALE_SECONDS else "stale"
            components["worker"] = {
                "status": worker_status,
                "heartbeat_age_seconds": worker_age,
            }
        except Exception:  # noqa: BLE001
            worker_status = "unknown"
            components["worker"] = {"status": "unknown"}

    healthy = db_ok and outbox_status in {"ok", "unknown"}
    if Config.require_worker_heartbeat() and worker_status != "ok":
        healthy = False

    # Configuration is not liveness: an OpenAI/SES outage does not change this
    # flag. Live provider checks belong outside the app (external monitor).
    components["providers"] = {
        "openai": {"configured": Config.openai_configured()},
        "email": {"configured": svc.email.is_configured()},
    }

    return (
        jsonify(
            {
                "status": "ok" if healthy else "degraded",
                "environment": Config.environment_name(),
                "release": Config.release_sha(),
                "components": components,
            }
        ),
        200 if healthy else 503,
    )
