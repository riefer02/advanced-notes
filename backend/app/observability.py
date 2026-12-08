"""Optional Sentry and structured logging helpers.

Sentry is enabled only when ``SENTRY_DSN`` is set. Logs are JSON when the app
runs outside tests, so Railway stores structured lines instead of bare text.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from contextlib import suppress
from datetime import UTC, datetime


class JsonFormatter(logging.Formatter):
    """One JSON object per log line, with a traceback when present."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging() -> None:
    """Send app logs to stdout as JSON without duplicate handlers."""
    root = logging.getLogger()
    if any(isinstance(handler.formatter, JsonFormatter) for handler in root.handlers):
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.handlers = [handler]
    root.setLevel(logging.INFO)


def init_sentry() -> bool:
    """Initialize Sentry when configured. Returns whether it was enabled."""
    dsn = os.getenv("SENTRY_DSN")
    if not dsn:
        return False
    try:
        import sentry_sdk
        from sentry_sdk.integrations.flask import FlaskIntegration

        from .config import Config

        sentry_sdk.init(
            dsn=dsn,
            integrations=[FlaskIntegration()],
            release=Config.release_sha(),
            traces_sample_rate=0.0,
            send_default_pii=False,
        )
        return True
    except Exception:  # noqa: BLE001 - observability must not block boot
        logging.getLogger(__name__).exception("Sentry initialization failed")
        return False


def capture_exception(exc: BaseException) -> None:
    """Report a background-thread exception when Sentry is active."""
    # Reporting must never raise.
    with suppress(Exception):
        import sentry_sdk

        sentry_sdk.capture_exception(exc)
