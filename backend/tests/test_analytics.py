"""Tests for self-hosted product analytics ingestion and admin aggregation."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from app.services.storage.analytics import compute_admin_insights
from tests.helpers import auth, make_app

ADMIN = "admin-user"


@pytest.fixture()
def app(tmp_path, monkeypatch):  # noqa: ANN001 - pytest fixture
    monkeypatch.setenv("ADMIN_USER_IDS", ADMIN)
    return make_app(tmp_path, monkeypatch=monkeypatch, db_name="analytics.db")


@pytest.fixture()
def client(app):  # noqa: ANN001 - pytest fixture
    return app.test_client()


def _post(client, body, user_id: str = "user-a"):  # noqa: ANN001, ANN201
    return client.post("/api/analytics/events", json=body, headers=auth(user_id))


def _summary(app, user_id: str):  # noqa: ANN001, ANN201
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
    return app.extensions["services"].storage.get_analytics_summary(user_id, since)


def test_valid_batch_is_stored_for_the_authenticated_user(client, app):  # noqa: ANN001
    response = _post(
        client,
        {
            "events": [
                {"name": "dashboard_viewed"},
                {
                    "name": "search.opened",
                    "properties": {"surface": "command", "result_count": 3},
                },
            ]
        },
    )

    assert response.status_code == 202
    assert response.get_json() == {"accepted": 2}

    summary = _summary(app, "user-a")
    assert summary["total_events"] == 2
    assert {item["name"]: item["count"] for item in summary["by_name"]} == {
        "dashboard_viewed": 1,
        "search.opened": 1,
    }


def test_empty_batch_is_rejected(client):  # noqa: ANN001
    response = _post(client, {"events": []})

    assert response.status_code == 400
    assert "must not be empty" in response.get_json()["error"]


def test_oversize_batch_is_rejected(client):  # noqa: ANN001
    response = _post(
        client,
        {"events": [{"name": "dashboard_viewed"} for _ in range(51)]},
    )

    assert response.status_code == 400
    assert "at most 50" in response.get_json()["error"]


@pytest.mark.parametrize(
    "name",
    [
        "Dashboard Viewed",
        "UPPER_CASE",
        "1_starts_with_digit",
        "has-dash",
        "trailing.",
        "",
        "a" * 65,
    ],
)
def test_invalid_event_names_are_rejected(client, name):  # noqa: ANN001
    response = _post(client, {"events": [{"name": name}]})

    assert response.status_code == 400


def test_non_object_properties_are_rejected(client):  # noqa: ANN001
    response = _post(
        client,
        {"events": [{"name": "dashboard_viewed", "properties": ["not", "an", "object"]}]},
    )

    assert response.status_code == 400
    assert "must be an object" in response.get_json()["error"]


def test_oversized_properties_are_rejected(client):  # noqa: ANN001
    response = _post(
        client,
        {"events": [{"name": "dashboard_viewed", "properties": {"blob": "x" * 4096}}]},
    )

    assert response.status_code == 400
    assert "2048 bytes" in response.get_json()["error"]


def test_too_many_property_keys_are_rejected(client):  # noqa: ANN001
    properties = {f"k{index}": index for index in range(21)}
    response = _post(
        client,
        {"events": [{"name": "dashboard_viewed", "properties": properties}]},
    )

    assert response.status_code == 400


def test_analytics_ingestion_requires_auth(client):  # noqa: ANN001
    response = client.post(
        "/api/analytics/events",
        json={"events": [{"name": "dashboard_viewed"}]},
    )

    assert response.status_code == 401


def test_events_are_scoped_to_their_user(client, app):  # noqa: ANN001
    _post(client, {"events": [{"name": "dashboard_viewed"}]}, user_id="user-a")
    _post(
        client,
        {"events": [{"name": "dashboard_viewed"}, {"name": "ask_submitted"}]},
        user_id="user-b",
    )

    summary_a = _summary(app, "user-a")
    summary_b = _summary(app, "user-b")

    assert summary_a["total_events"] == 1
    assert [item["name"] for item in summary_a["by_name"]] == ["dashboard_viewed"]
    assert summary_b["total_events"] == 2
    assert {item["name"] for item in summary_b["by_name"]} == {
        "dashboard_viewed",
        "ask_submitted",
    }
    assert _summary(app, "user-c")["total_events"] == 0


def test_admin_summary_requires_admin(client, app):  # noqa: ANN001
    _post(client, {"events": [{"name": "dashboard_viewed"}]}, user_id="user-a")

    forbidden = client.get("/api/admin/analytics/summary", headers=auth("not-an-admin"))
    unauthenticated = client.get("/api/admin/analytics/summary")

    assert forbidden.status_code == 403
    assert unauthenticated.status_code == 401


def test_admin_summary_aggregates_without_per_user_detail(client, app):  # noqa: ANN001
    _post(
        client,
        {"events": [{"name": "dashboard_viewed", "properties": {"secret": "do-not-leak"}}]},
        user_id="user-a",
    )
    _post(
        client,
        {"events": [{"name": "dashboard_viewed"}, {"name": "feedback_submitted"}]},
        user_id="user-b",
    )

    response = client.get("/api/admin/analytics/summary?days=7", headers=auth(ADMIN))

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["days"] == 7
    assert payload["total_events"] == 3
    assert payload["unique_users"] == 2
    assert {item["name"]: item["count"] for item in payload["by_name"]} == {
        "dashboard_viewed": 2,
        "feedback_submitted": 1,
    }
    assert len(payload["daily"]) == 7
    assert sum(day["count"] for day in payload["daily"]) == 3
    # Aggregates only: no user ids and no property payloads.
    assert "do-not-leak" not in response.get_data(as_text=True)
    assert "user-a" not in response.get_data(as_text=True)
    assert "user-b" not in response.get_data(as_text=True)


@pytest.mark.parametrize("days", ["0", "366", "abc"])
def test_admin_summary_validates_days(client, days):  # noqa: ANN001
    response = client.get(f"/api/admin/analytics/summary?days={days}", headers=auth(ADMIN))

    assert response.status_code == 400


def _event(
    user_id: str,
    name: str,
    when: datetime,
    status: str | None = None,
) -> tuple[str, str, str | None, datetime]:
    properties = json.dumps({"status": status}) if status else None
    return (user_id, name, properties, when)


def test_compute_admin_insights_activation_north_star_breadth_and_cohorts():
    now = datetime(2026, 11, 30, 12, 0)
    since = now - timedelta(days=30)

    events = [
        # u1: activated, returns in W1/W2/W3, answers in the last 7 days.
        _event("u1", "note_created", datetime(2026, 11, 2, 10, 0)),
        _event("u1", "question_answered", datetime(2026, 11, 3, 11, 0)),
        _event("u1", "note_created", datetime(2026, 11, 10, 9, 0)),
        _event("u1", "question_answered", datetime(2026, 11, 17, 9, 0)),
        _event("u1", "question_answered", datetime(2026, 11, 29, 9, 0)),
        _event("u1", "citation_opened", datetime(2026, 11, 29, 9, 5)),
        # u2: never answers, but returns in W1 and W3.
        _event("u2", "dashboard_viewed", datetime(2026, 11, 2, 12, 0)),
        _event("u2", "note_created", datetime(2026, 11, 10, 12, 0)),
        _event("u2", "question_answered", datetime(2026, 11, 29, 12, 0)),
        # u3: activated, uses two domains, returns in W2.
        _event("u3", "note_created", datetime(2026, 11, 9, 9, 0)),
        _event("u3", "meal_logged", datetime(2026, 11, 9, 9, 5)),
        _event("u3", "question_answered", datetime(2026, 11, 9, 10, 0)),
        _event("u3", "dashboard_viewed", datetime(2026, 11, 29, 10, 0)),
        # u4: captures a note but never gets an answer.
        _event("u4", "note_created", datetime(2026, 11, 16, 8, 0)),
    ]
    first_seen = {
        "u1": datetime(2026, 11, 2, 10, 0),
        "u2": datetime(2026, 11, 2, 12, 0),
        "u3": datetime(2026, 11, 9, 9, 0),
        "u4": datetime(2026, 11, 16, 8, 0),
    }

    insights = compute_admin_insights(events, first_seen, since, now)

    activation = insights["activation"]
    assert activation["new_users"] == 4
    assert activation["mature_users"] == 4
    assert activation["activated_users"] == 2
    assert activation["rate"] == pytest.approx(0.5)

    north_star = insights["north_star"]
    assert north_star["answered_questions"] == 2
    assert north_star["active_users"] == 3
    assert north_star["per_active_user"] == pytest.approx(2 / 3)

    trust = insights["trust"]
    assert trust["answers"] == 2
    assert trust["citation_opens"] == 1
    assert trust["rate"] == pytest.approx(0.5)

    breadth = insights["breadth"]
    assert breadth["active_users"] == 4
    assert breadth["multi_domain_users"] == 1
    assert breadth["rate"] == pytest.approx(0.25)

    cohorts = {row["week_start"]: row for row in insights["cohorts"]}

    first_week = cohorts["2026-11-02"]
    assert first_week["cohort_size"] == 2
    assert first_week["w1"] == pytest.approx(1.0)
    assert first_week["w2"] == pytest.approx(0.5)
    assert first_week["w3"] == pytest.approx(1.0)
    # W4 has not fully elapsed at `now`, so it is unobservable, not 0%.
    assert first_week["w4"] is None

    second_week = cohorts["2026-11-09"]
    assert second_week["cohort_size"] == 1
    assert second_week["w1"] == pytest.approx(0.0)
    assert second_week["w2"] == pytest.approx(1.0)
    assert second_week["w3"] is None

    third_week = cohorts["2026-11-16"]
    assert third_week["cohort_size"] == 1
    assert third_week["w1"] == pytest.approx(0.0)
    assert third_week["w2"] is None


def test_north_star_counts_legacy_successful_ask_submitted():
    now = datetime(2026, 11, 30, 12, 0)
    since = now - timedelta(days=7)
    events = [
        _event("u1", "ask_submitted", now - timedelta(days=1), status="success"),
        _event("u1", "ask_submitted", now - timedelta(days=1), status="failure"),
        _event("u2", "question_answered", now - timedelta(days=1)),
        _event("u3", "dashboard_viewed", now - timedelta(days=1)),
    ]
    first_seen = {
        "u1": now - timedelta(days=1),
        "u2": now - timedelta(days=1),
        "u3": now - timedelta(days=1),
    }

    insights = compute_admin_insights(events, first_seen, since, now)

    assert insights["north_star"]["answered_questions"] == 2
    assert insights["north_star"]["active_users"] == 3


def test_admin_summary_includes_insights(client):  # noqa: ANN001
    _post(
        client,
        {"events": [{"name": "note_created"}, {"name": "question_answered"}]},
        user_id="user-a",
    )

    response = client.get("/api/admin/analytics/summary?days=7", headers=auth(ADMIN))

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["activation"]["new_users"] == 1
    assert payload["activation"]["mature_users"] == 0
    assert payload["activation"]["activated_users"] == 0
    assert payload["north_star"]["answered_questions"] == 1
    assert payload["breadth"]["active_users"] == 1
    assert len(payload["cohorts"]) == 1
    assert payload["cohorts"][0]["cohort_size"] == 1
    # Not enough time has elapsed for any retention offset.
    assert payload["cohorts"][0]["w1"] is None
    assert "user-a" not in response.get_data(as_text=True)


def test_north_star_does_not_double_count_paired_ask_events():
    now = datetime(2026, 11, 30, 12, 0)
    since = now - timedelta(days=7)
    moment = now - timedelta(days=1)
    events = [
        _event("u1", "question_answered", moment),
        _event("u1", "ask_submitted", moment, status="success"),
        _event("u1", "question_answered", moment),
        _event("u1", "ask_submitted", moment, status="success"),
    ]
    first_seen = {"u1": moment}

    insights = compute_admin_insights(events, first_seen, since, now)

    assert insights["north_star"]["answered_questions"] == 2


def test_activation_excludes_users_whose_window_has_not_matured():
    now = datetime(2026, 11, 30, 12, 0)
    since = now - timedelta(days=30)
    recent = now - timedelta(days=1)
    old = now - timedelta(days=10)
    events = [
        _event("recent", "note_created", recent),
        _event("recent", "question_answered", recent),
        _event("old", "note_created", old),
        _event("old", "question_answered", old),
    ]
    first_seen = {"recent": recent, "old": old}

    insights = compute_admin_insights(events, first_seen, since, now)

    activation = insights["activation"]
    assert activation["new_users"] == 2
    assert activation["mature_users"] == 1
    assert activation["activated_users"] == 1
    assert activation["rate"] == pytest.approx(1.0)


def test_prune_analytics_events_keeps_first_seen(app):  # noqa: ANN001
    from app.database import AnalyticsEvent

    svc = app.extensions["services"]
    now = datetime.now(UTC).replace(tzinfo=None)
    with svc.storage._session_scope() as session:
        session.add_all(
            [
                AnalyticsEvent(
                    id="first",
                    user_id="user-a",
                    name="dashboard_viewed",
                    created_at=now - timedelta(days=500),
                ),
                AnalyticsEvent(
                    id="old",
                    user_id="user-a",
                    name="dashboard_viewed",
                    created_at=now - timedelta(days=400),
                ),
                AnalyticsEvent(
                    id="new",
                    user_id="user-a",
                    name="dashboard_viewed",
                    created_at=now,
                ),
            ]
        )

    deleted = svc.storage.prune_analytics_events(older_than_days=365)

    # The earliest event is kept so the user is not reclassified as new; only
    # the other expired row is deleted.
    assert deleted == 1
    with svc.storage._session_scope() as session:
        remaining = {row.id for row in session.query(AnalyticsEvent).all()}
    assert remaining == {"first", "new"}

    summary = svc.storage.get_admin_analytics_summary(
        since=now - timedelta(days=30), days=30, now=now
    )
    assert summary["activation"]["new_users"] == 0


def test_nested_property_values_are_rejected(client):  # noqa: ANN001
    response = _post(
        client,
        {
            "events": [
                {
                    "name": "dashboard_viewed",
                    "properties": {"nested": {"a": 1}},
                }
            ]
        },
    )

    assert response.status_code == 400
    assert "scalars" in response.get_json()["error"]


def test_long_property_strings_are_rejected(client):  # noqa: ANN001
    response = _post(
        client,
        {"events": [{"name": "dashboard_viewed", "properties": {"blob": "x" * 201}}]},
    )

    assert response.status_code == 400
    assert "scalars" in response.get_json()["error"]


def test_daily_event_cap_is_enforced(client, monkeypatch):  # noqa: ANN001
    import app.routes.analytics as analytics_routes

    monkeypatch.setattr(analytics_routes, "MAX_EVENTS_PER_USER_PER_DAY", 1)

    first = _post(client, {"events": [{"name": "dashboard_viewed"}]})
    second = _post(client, {"events": [{"name": "dashboard_viewed"}]})

    assert first.status_code == 202
    assert second.status_code == 429
