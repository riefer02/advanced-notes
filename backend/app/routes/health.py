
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

    These signals describe the private worker and audit bookkeeping, never note
    content. Missing signals fail closed so a silent worker still alerts.
    """
    healthy = True
    components: dict = {}

    worker_age = _age_seconds(storage.get_heartbeat(_EMBEDDING_WORKER))
    if worker_age is None:
        worker_status = "missing"
    elif worker_age > Config.OPS_MCP_EMBEDDING_WORKER_STALE_SECONDS:
        worker_status = "stale"
    else:
        worker_status = "ok"
    healthy = healthy and worker_status == "ok"
    components["embedding_worker"] = {
        "status": worker_status,
        "heartbeat_age_seconds": worker_age,
        "stale_after_seconds": Config.OPS_MCP_EMBEDDING_WORKER_STALE_SECONDS,
    }

    backlog = storage.get_note_embedding_backlog()
    oldest_age = backlog.get("oldest_pending_age_seconds")
    if backlog.get("exhausted", 0) > 0:
        backlog_status = "failed"
    elif oldest_age is not None and oldest_age > Config.OPS_MCP_EMBEDDING_BACKLOG_SECONDS:
        backlog_status = "stale"
    else:
        backlog_status = "ok"
    healthy = healthy and backlog_status == "ok"
    components["embedding_backlog"] = {
        "status": backlog_status,
        "stale_after_seconds": Config.OPS_MCP_EMBEDDING_BACKLOG_SECONDS,
        **backlog,
    }

    pending, oldest = storage.get_mcp_revocation_backlog()
    revocation_age = _age_seconds(oldest)
    over_count = pending > Config.OPS_MCP_REVOCATION_BACKLOG_COUNT
    over_age = (
        revocation_age is not None
        and revocation_age > Config.OPS_MCP_REVOCATION_BACKLOG_SECONDS
    )
    revocation_status = "stale" if over_count or over_age else "ok"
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
        if not svc.storage.ping():
            raise RuntimeError("database unavailable")
        healthy, components = _mcp_components(svc.storage)
    except Exception:  # noqa: BLE001 - a probe must never raise
        return (
            jsonify(
                {
                    "status": "unavailable",
                    "enabled": True,
                    "components": {"database": {"status": "unknown"}},
                }
            ),
            503,
        )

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
