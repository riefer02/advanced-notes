"""Route-level tests for charge-first AI quota.

The monthly limit is charged before the provider call so a burst of parallel
requests cannot all observe the same ``used`` value.
"""

from __future__ import annotations

from dataclasses import replace

USER = {"X-Test-User-Id": "quota-user"}


def _install_real_usage(app, limit: int):
    from app.database import UsageQuota
    from app.services.usage_tracking import UsageTrackingService

    services = app.extensions["services"]
    usage = UsageTrackingService(session_factory=services.storage.session_factory)
    app.extensions["services"] = replace(services, usage_tracking=usage)

    usage.get_or_create_quota("quota-user")
    with usage._get_session() as session:
        row = (
            session.query(UsageQuota)
            .filter(UsageQuota.user_id == "quota-user")
            .one()
        )
        row.ai_calls_limit = limit

    return usage


def test_ask_is_blocked_once_the_charged_limit_is_reached(client, app):  # noqa: ANN001
    usage = _install_real_usage(app, limit=1)

    first = client.post("/api/ask", json={"query": "what did I write"}, headers=USER)
    assert first.status_code == 200

    second = client.post("/api/ask", json={"query": "and again"}, headers=USER)
    assert second.status_code == 429
    assert second.get_json()["quota"]["used"] == 1
    assert second.get_json()["quota"]["limit"] == 1

    assert usage.get_current_usage("quota-user").ai_calls_used == 1


def test_failed_ai_request_is_refunded(client, app, monkeypatch):  # noqa: ANN001
    usage = _install_real_usage(app, limit=1)

    def _boom(*args, **kwargs):
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(app.extensions["services"].asker, "answer", _boom)

    response = client.post("/api/ask", json={"query": "anything"}, headers=USER)

    assert response.status_code >= 500
    # The user was not charged for a call that never produced an answer.
    assert usage.get_current_usage("quota-user").ai_calls_used == 0
