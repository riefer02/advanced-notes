"""Regression tests for concurrent note edits.

Two writers used to both insert a revision for the same version and collide on
``uq_note_revisions_note_version``: the loser got an opaque 500 and its edit
was dropped. The API now compares versions and returns 409 instead.
"""

from __future__ import annotations

USER = {"X-Test-User-Id": "concurrency-user"}


def _create(client, content: str = "one") -> dict:
    response = client.post("/api/notes", json={"content": content}, headers=USER)
    assert response.status_code == 201
    return response.get_json()


def test_stale_edit_returns_409_and_keeps_the_newer_body(client):
    note = _create(client)

    first = client.put(
        f"/api/notes/{note['id']}",
        json={"content": "two", "version": note["version"]},
        headers=USER,
    )
    assert first.status_code == 200
    assert first.get_json()["version"] == note["version"] + 1

    stale = client.put(
        f"/api/notes/{note['id']}",
        json={"content": "stale edit", "version": note["version"]},
        headers=USER,
    )
    assert stale.status_code == 409
    assert stale.get_json()["current_version"] == note["version"] + 1

    current = client.get(f"/api/notes/{note['id']}", headers=USER).get_json()
    assert current["content"] == "two"
    assert current["version"] == note["version"] + 1


def test_edit_without_version_still_succeeds(client):
    note = _create(client)
    response = client.put(
        f"/api/notes/{note['id']}", json={"content": "two"}, headers=USER
    )
    assert response.status_code == 200
    assert response.get_json()["content"] == "two"


def test_non_integer_version_is_rejected(client):
    note = _create(client)
    response = client.put(
        f"/api/notes/{note['id']}",
        json={"content": "two", "version": "not-a-number"},
        headers=USER,
    )
    assert response.status_code == 400


def test_each_successful_edit_adds_exactly_one_revision(client):
    note = _create(client)
    note_id = note["id"]

    for index, content in enumerate(["two", "three", "four"], start=1):
        response = client.put(
            f"/api/notes/{note_id}",
            json={"content": content, "version": note["version"] + index - 1},
            headers=USER,
        )
        assert response.status_code == 200

    revisions = client.get(f"/api/notes/{note_id}/revisions", headers=USER).get_json()
    assert [revision["version"] for revision in revisions["revisions"]] == [3, 2, 1]
