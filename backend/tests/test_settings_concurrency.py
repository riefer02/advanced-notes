"""Regression tests for settings bootstrap and profile claims.

`GET /api/settings` lazily creates the row; concurrent first reads used to
collide on ``user_settings.user_id`` and return 500.
"""

from __future__ import annotations

import threading


def test_concurrent_first_settings_reads_never_raise(app):
    storage = app.extensions["services"].storage
    results: list[object] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(8)

    def worker() -> None:
        try:
            barrier.wait(timeout=5)
            for _ in range(10):
                results.append(storage.get_user_settings("settings-race-user"))
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(results) == 80
    assert {settings.user_id for settings in results} == {"settings-race-user"}


def test_profile_bootstrap_uses_the_verified_claims(client):
    response = client.get(
        "/api/profile",
        headers={
            "X-Test-User-Id": "claims-user",
            "X-Test-User-Email": "ada@example.com",
            "X-Test-User-Name": "Ada Lovelace",
        },
    )

    assert response.status_code == 200
    profile = response.get_json()
    assert profile["display_name"] == "Ada Lovelace"
    assert profile["email"] == "ada@example.com"
