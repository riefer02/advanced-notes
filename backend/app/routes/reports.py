"""Public, rate-limited "report a problem" endpoint.

The frontend shows this when the API is reachable but something is broken.
If the API is down entirely, the frontend falls back to a mailto link.
"""

from __future__ import annotations

import logging

from flask import Blueprint, current_app, g, jsonify, request

from ..auth import optional_auth
from ..config import Config
from ..services.container import get_services
from ..services.rate_limit import SlidingWindowLimiter
from ._helpers import api_error, json_object

logger = logging.getLogger(__name__)

bp = Blueprint("reports", __name__)

_ip_limiter = SlidingWindowLimiter(
    Config.REPORT_RATE_LIMIT_PER_IP, Config.REPORT_RATE_WINDOW_SECONDS
)
_user_limiter = SlidingWindowLimiter(
    Config.REPORT_RATE_LIMIT_PER_USER, Config.REPORT_RATE_WINDOW_SECONDS
)


def _client_ip() -> str:
    if current_app.config.get("TRUST_PROXY_HEADERS"):
        # ProxyFix has already replaced remote_addr with the client address.
        return (request.remote_addr or "unknown")[:64]
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.remote_addr or "unknown")[:64]


@bp.post("/report-problem")
@optional_auth
def report_problem():
    """Accept a short problem report and queue an admin notification."""
    data = json_object(required=False)

    message = str(data.get("message") or "").strip()[:2000]
    page = str(data.get("page") or request.referrer or "").strip()[:500]
    contact_email = str(data.get("email") or "").strip()[:320]
    ip = _client_ip()
    user_id = getattr(g, "user_id", None)

    retry_after = str(Config.REPORT_RATE_WINDOW_SECONDS)
    if not _ip_limiter.allow(f"ip:{ip}"):
        return api_error(
            "Too many reports from this connection. Please try again later.",
            429,
            {"Retry-After": retry_after},
        )
    if user_id and not _user_limiter.allow(f"user:{user_id}"):
        return api_error(
            "Too many reports from this account. Please try again later.",
            429,
            {"Retry-After": retry_after},
        )

    try:
        svc = get_services()
        # Persist first: a broken mail path must never lose a report.
        report_id = svc.storage.create_problem_report(
            user_id=user_id,
            message=message or None,
            page=page or None,
            contact_email=contact_email or None,
            ip=ip,
            user_agent=request.user_agent.string[:300] or None,
        )
    except Exception:
        logger.exception("Failed to persist problem report")
        return api_error(
            "Could not record your report right now. Please email support directly.",
            503,
        )

    try:
        queued = svc.email.send_problem_report_notification(
            report_id=report_id,
            message=message,
            page=page or request.referrer or "",
            ip=ip,
            user_id=user_id,
            user_agent=request.user_agent.string[:300],
            contact_email=contact_email,
        )
        if queued:
            svc.storage.mark_problem_report_notified(report_id)
    except Exception:  # noqa: BLE001 - the report is already safely stored
        logger.exception("Failed to queue problem report notification")

    return jsonify({"status": "received", "report_id": report_id}), 202
