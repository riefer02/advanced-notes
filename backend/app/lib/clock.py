"""Time helpers.

All persisted timestamps in this app are naive UTC: SQLite has no timezone
type, and several columns are compared against each other, so mixing naive and
aware datetimes raises `TypeError`. Keep the conversion in one place rather
than calling `datetime.utcnow()` (deprecated since 3.12, removed in 3.14).

The end state is timezone-aware `DateTime(timezone=True)` columns plus a data
migration; until that lands, `utc_now()` is the single sanctioned source of
"now" for storage code.
"""

from __future__ import annotations

from datetime import UTC, datetime


def utc_now() -> datetime:
    """Return the current UTC time as a naive datetime, matching DB columns."""
    return datetime.now(UTC).replace(tzinfo=None)


def utc_today() -> datetime.date:
    """Return today's date in UTC, independent of the server's local timezone."""
    return datetime.now(UTC).date()
