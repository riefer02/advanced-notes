"""Application-level errors that map to HTTP responses.

Kept separate from `routes._helpers` so the app factory can register handlers
without importing route code (which imports services, which builds clients).
"""

from __future__ import annotations

from typing import Any


class RequestValidationError(Exception):
    """The request body does not match the endpoint's expected schema.

    Raised by `routes._helpers.json_object` / `parse_json` and rendered as a
    JSON 400 by the handler in `create_app`. The message is client-safe by
    construction: it never contains SQL, paths, or upstream details.
    """

    def __init__(self, message: str, details: list[dict[str, Any]] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or []
