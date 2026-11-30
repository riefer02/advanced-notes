"""Product analytics storage: durable, user-scoped event counts.

The table intentionally stores only an event name, a small JSON bag of
IDs/enums/counts, and a timestamp. No IP, user agent, referrer, or free text.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import desc, func, select, text

from ...database import AnalyticsEvent as AnalyticsEventORM

ACTIVATION_WINDOW = timedelta(days=7)
NORTH_STAR_WINDOW = timedelta(days=7)
MAX_COHORT_WEEKS = 8
COHORT_OFFSETS = 4

# Events that represent a domain the user actually used. Used for the
# "is breadth a moat?" test: how many active users touch 2+ domains.
DOMAIN_EVENTS = {
    "note_created": "notes",
    "meal_logged": "meals",
    "vinyl_added": "vinyl",
}


class AnalyticsStorageMixin:
    """Batch ingestion and aggregate reads for self-hosted product analytics."""

    def record_analytics_events(
        self,
        user_id: str,
        events: list[dict[str, Any]],
    ) -> int:
        """Insert a validated batch of events for one user.

        Each event is ``{"name": str, "properties": dict | None}``. Properties
        are re-serialized here so callers cannot smuggle in non-JSON values.
        """
        now = datetime.now(UTC).replace(tzinfo=None)
        rows = [
            AnalyticsEventORM(
                id=str(uuid4()),
                user_id=user_id,
                name=str(event["name"])[:64],
                properties_json=(
                    json.dumps(event["properties"], separators=(",", ":"))
                    if event.get("properties") is not None
                    else None
                ),
                created_at=now,
            )
            for event in events
        ]
        if not rows:
            return 0
        with self._session_scope() as session:
            session.add_all(rows)
        return len(rows)

    def count_analytics_events_since(self, user_id: str, since: datetime) -> int:
        """Event count for one user since ``since`` (used by the daily cap)."""
        with self._session_scope() as session:
            return int(
                session.query(func.count(AnalyticsEventORM.id))
                .filter(
                    AnalyticsEventORM.user_id == user_id,
                    AnalyticsEventORM.created_at >= since,
                )
                .scalar()
                or 0
            )

    def prune_analytics_events(self, older_than_days: int = 365) -> int:
        """Delete old analytics while preserving each user's first event.

        ``first_seen`` is derived from the earliest event, so deleting it would
        reclassify a returning user as "new" and corrupt activation/cohorts.
        Keep the earliest event per user and delete the rest in batches.

        On PostgreSQL this runs under a transaction-scoped advisory lock so the
        worker in each Gunicorn process cannot run the same large delete at
        once. SQLite (dev/tests) runs directly.
        """
        cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=max(1, older_than_days))
        with self._session_scope() as session:
            if self.dialect == "postgresql":
                locked = session.execute(
                    text("SELECT pg_try_advisory_xact_lock(:key)"),
                    {"key": 0x5A17C5},
                ).scalar()
                if not locked:
                    return 0

            first_seen = dict(
                session.query(
                    AnalyticsEventORM.user_id,
                    func.min(AnalyticsEventORM.created_at),
                )
                .group_by(AnalyticsEventORM.user_id)
                .all()
            )
            old_rows = (
                session.query(
                    AnalyticsEventORM.id,
                    AnalyticsEventORM.user_id,
                    AnalyticsEventORM.created_at,
                )
                .filter(AnalyticsEventORM.created_at < cutoff)
                .all()
            )
            keep_ids = {
                row_id
                for row_id, user_id, created_at in old_rows
                if first_seen.get(user_id) == created_at
            }
            delete_ids = [
                row_id for row_id, _user_id, _created_at in old_rows if row_id not in keep_ids
            ]

            deleted = 0
            for start in range(0, len(delete_ids), 5000):
                batch = delete_ids[start : start + 5000]
                deleted += (
                    session.query(AnalyticsEventORM)
                    .filter(AnalyticsEventORM.id.in_(batch))
                    .delete(synchronize_session=False)
                )
        return int(deleted or 0)

    def get_analytics_summary(self, user_id: str, since: datetime) -> dict[str, Any]:
        """User-scoped totals by event name over the window starting at ``since``."""
        count_col = func.count(AnalyticsEventORM.id)
        with self._session_scope() as session:
            rows = (
                session.query(AnalyticsEventORM.name, count_col)
                .filter(
                    AnalyticsEventORM.user_id == user_id,
                    AnalyticsEventORM.created_at >= since,
                )
                .group_by(AnalyticsEventORM.name)
                .order_by(desc(count_col), AnalyticsEventORM.name)
                .all()
            )
        by_name = [{"name": row[0], "count": int(row[1] or 0)} for row in rows]
        return {
            "total_events": sum(item["count"] for item in by_name),
            "by_name": by_name,
        }

    def get_admin_analytics_summary(
        self, since: datetime, days: int, now: datetime | None = None
    ) -> dict[str, Any]:
        """Aggregate counts and product insights across all users.

        Returns totals by event name, per-day counts, a distinct-user count,
        activation, the north-star ratio, breadth, and weekly retention
        cohorts. It never returns a per-user breakdown or event properties, so
        the admin view cannot be used to inspect an individual's activity.

        Rows are aggregated in Python rather than with database-specific date
        functions, so SQLite (dev/tests) and PostgreSQL (prod) agree. The
        analytics table is intentionally small and has a retention follow-up;
        revisit this if event volume grows.
        """
        now = now or datetime.now(UTC).replace(tzinfo=None)
        start_day = since.date()

        with self._session_scope() as session:
            total_events = int(
                session.query(func.count(AnalyticsEventORM.id))
                .filter(AnalyticsEventORM.created_at >= since)
                .scalar()
                or 0
            )
            unique_users = int(
                session.query(func.count(func.distinct(AnalyticsEventORM.user_id)))
                .filter(AnalyticsEventORM.created_at >= since)
                .scalar()
                or 0
            )
            name_rows = (
                session.query(
                    AnalyticsEventORM.name,
                    func.count(AnalyticsEventORM.id),
                )
                .filter(AnalyticsEventORM.created_at >= since)
                .group_by(AnalyticsEventORM.name)
                .all()
            )
            # Only user/name/time are needed for cohort math. Properties are
            # read separately for legacy ask_submitted rows, so the 2KB column
            # is not loaded for every event.
            rows = (
                session.query(
                    AnalyticsEventORM.user_id,
                    AnalyticsEventORM.name,
                    AnalyticsEventORM.created_at,
                )
                .filter(AnalyticsEventORM.created_at >= since)
                .all()
            )
            # Bound the all-time first-seen scan to users active in the window.
            active_user_ids = (
                select(AnalyticsEventORM.user_id)
                .where(AnalyticsEventORM.created_at >= since)
                .distinct()
            )
            first_rows = (
                session.query(
                    AnalyticsEventORM.user_id,
                    func.min(AnalyticsEventORM.created_at),
                )
                .filter(AnalyticsEventORM.user_id.in_(active_user_ids))
                .group_by(AnalyticsEventORM.user_id)
                .all()
            )
            legacy_rows = (
                session.query(
                    AnalyticsEventORM.user_id,
                    AnalyticsEventORM.properties_json,
                    AnalyticsEventORM.created_at,
                )
                .filter(
                    AnalyticsEventORM.created_at >= since,
                    AnalyticsEventORM.name == "ask_submitted",
                )
                .all()
            )

        events = [(str(user_id), str(name), None, created_at) for user_id, name, created_at in rows]
        first_seen = {str(user_id): created_at for user_id, created_at in first_rows}
        legacy_ask_successes = {
            (str(user_id), created_at)
            for user_id, properties_json, created_at in legacy_rows
            if _is_ask_success(properties_json)
        }

        by_name_counter: Counter[str] = Counter(
            {str(name): int(count or 0) for name, count in name_rows}
        )
        daily_counter: Counter[str] = Counter()
        active_users: set[str] = set()
        for user_id, _name, _properties, created_at in events:
            daily_counter[created_at.date().isoformat()] += 1
            active_users.add(user_id)

        daily = []
        for offset in range(max(days, 0)):
            day = (start_day + timedelta(days=offset)).isoformat()
            daily.append({"date": day, "count": daily_counter.get(day, 0)})

        insights = compute_admin_insights(
            events,
            first_seen,
            since,
            now,
            legacy_ask_successes=legacy_ask_successes,
        )

        return {
            "total_events": total_events,
            "unique_users": unique_users,
            "by_name": [
                {"name": name, "count": count}
                for name, count in sorted(
                    by_name_counter.items(), key=lambda item: (-item[1], item[0])
                )
            ],
            "daily": daily,
            **insights,
        }


def compute_admin_insights(
    events: list[tuple[str, str, str | None, datetime]],
    first_seen: dict[str, datetime],
    since: datetime,
    now: datetime,
    legacy_ask_successes: set[tuple[str, datetime]] | None = None,
) -> dict[str, Any]:
    """Pure cohort/funnel math over ``(user_id, name, properties, created_at)``.

    Kept free of database access so the activation, north-star, breadth, and
    retention definitions can be tested directly.
    """
    events_by_user: dict[str, list[tuple[str, datetime]]] = defaultdict(list)
    times_by_user: dict[str, list[datetime]] = defaultdict(list)
    active_users: set[str] = set()

    for user_id, name, _properties, created_at in events:
        events_by_user[user_id].append((name, created_at))
        times_by_user[user_id].append(created_at)
        active_users.add(user_id)

    new_users = {user_id for user_id, seen in first_seen.items() if seen >= since}

    # Activation: only users whose 7-day window has fully elapsed can be
    # classified. Including fresh signups would bias the rate downward because
    # they still have time to activate.
    activation_cutoff = now - ACTIVATION_WINDOW
    mature_users = {user_id for user_id in new_users if first_seen[user_id] <= activation_cutoff}

    activated_users = 0
    for user_id in mature_users:
        cutoff = first_seen[user_id] + ACTIVATION_WINDOW
        names = {
            name for name, created_at in events_by_user.get(user_id, []) if created_at <= cutoff
        }
        if "note_created" in names and "question_answered" in names:
            activated_users += 1

    activation_rate = activated_users / len(mature_users) if mature_users else 0.0

    # North star: answered questions per active user in the last 7 days.
    # A successful Ask emits both `question_answered` and the legacy
    # `ask_submitted` success event, so take the larger per-user count rather
    # than summing both (which would double count new data).
    north_star_since = max(since, now - NORTH_STAR_WINDOW)
    north_star_events = [event for event in events if event[3] >= north_star_since]
    answered_by_user: dict[str, int] = defaultdict(int)
    for user_id, name, _properties, _created_at in north_star_events:
        if name == "question_answered":
            answered_by_user[user_id] += 1

    if legacy_ask_successes is None:
        legacy_ask_successes = {
            (user_id, created_at)
            for user_id, name, properties, created_at in events
            if name == "ask_submitted" and _is_ask_success(properties)
        }
    legacy_answered_by_user: dict[str, int] = defaultdict(int)
    for user_id, created_at in legacy_ask_successes:
        if created_at >= north_star_since:
            legacy_answered_by_user[user_id] += 1

    answered_questions = sum(
        max(answered_by_user[user_id], legacy_answered_by_user[user_id])
        for user_id in set(answered_by_user) | set(legacy_answered_by_user)
    )
    north_star_users = {event[0] for event in north_star_events}
    per_active_user = answered_questions / len(north_star_users) if north_star_users else 0.0
    north_star_days = 7 if now - since >= NORTH_STAR_WINDOW else max(1, (now - since).days + 1)

    citation_opens = sum(
        1 for _uid, name, _properties, _created_at in north_star_events if name == "citation_opened"
    )
    citation_rate = min(1.0, citation_opens / answered_questions) if answered_questions else 0.0

    # Breadth: do active users actually use more than one domain?
    domains_by_user: dict[str, set[str]] = defaultdict(set)
    for user_id, name, _properties, _created_at in events:
        domain = DOMAIN_EVENTS.get(name)
        if domain is not None:
            domains_by_user[user_id].add(domain)
    multi_domain_users = sum(
        1 for user_id in active_users if len(domains_by_user.get(user_id, set())) >= 2
    )
    breadth_rate = multi_domain_users / len(active_users) if active_users else 0.0

    cohorts = _build_cohorts(new_users, first_seen, times_by_user, now)

    return {
        "activation": {
            "window_days": ACTIVATION_WINDOW.days,
            "new_users": len(new_users),
            "mature_users": len(mature_users),
            "activated_users": activated_users,
            "rate": activation_rate,
        },
        "north_star": {
            "window_days": north_star_days,
            "answered_questions": answered_questions,
            "active_users": len(north_star_users),
            "per_active_user": per_active_user,
        },
        "trust": {
            "answers": answered_questions,
            "citation_opens": citation_opens,
            "rate": citation_rate,
        },
        "breadth": {
            "active_users": len(active_users),
            "multi_domain_users": multi_domain_users,
            "rate": breadth_rate,
        },
        "cohorts": cohorts,
    }


def _build_cohorts(
    new_users: set[str],
    first_seen: dict[str, datetime],
    times_by_user: dict[str, list[datetime]],
    now: datetime,
) -> list[dict[str, Any]]:
    """Weekly retention for new-user cohorts, at week offsets 1–4.

    A rate is ``None`` when the offset window has not fully elapsed yet, so a
    fresh cohort never reads as "0% retained" just because the future is
    unobservable.
    """
    cohort_users: dict[datetime, list[str]] = defaultdict(list)
    for user_id in new_users:
        cohort_users[_week_start(first_seen[user_id])].append(user_id)

    week_starts = sorted(cohort_users)[-MAX_COHORT_WEEKS:]
    cohorts: list[dict[str, Any]] = []

    for week_start in week_starts:
        users = cohort_users[week_start]
        row: dict[str, Any] = {
            "week_start": week_start.date().isoformat(),
            "cohort_size": len(users),
        }
        for offset in range(1, COHORT_OFFSETS + 1):
            window_start = week_start + timedelta(days=7 * offset)
            window_end = window_start + timedelta(days=7)
            key = f"w{offset}"
            if window_end > now:
                row[key] = None
                continue
            retained = 0
            for user_id in users:
                if any(
                    window_start <= created_at < window_end
                    for created_at in times_by_user.get(user_id, [])
                ):
                    retained += 1
            row[key] = retained / len(users) if users else 0.0
        cohorts.append(row)

    return cohorts


def _week_start(value: datetime) -> datetime:
    """Monday 00:00 for the week containing ``value``."""
    return (value - timedelta(days=value.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )


def _is_ask_success(properties_json: str | None) -> bool:
    """True for legacy ``ask_submitted`` events that succeeded."""
    if not properties_json:
        return False
    try:
        properties = json.loads(properties_json)
    except (TypeError, ValueError):
        return False
    return isinstance(properties, dict) and properties.get("status") == "success"
