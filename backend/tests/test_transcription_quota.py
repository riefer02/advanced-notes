"""Charge-first behaviour for transcription minutes and optional AI steps.

Transcription bills by minutes, which are only known after the provider
responds. The request therefore charges a one-minute deposit, records the real
duration, then releases the deposit, so the net charge is exact.
"""

from __future__ import annotations

from dataclasses import replace

USER = {"X-Test-User-Id": "quota-user"}
AUDIO_HEADERS = {**USER, "Content-Type": "audio/m4a"}


def _install_real_usage(app, *, minutes: int = 10, ai_calls: int = 10):  # noqa: ANN001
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
        row.transcription_minutes_limit = minutes
        row.ai_calls_limit = ai_calls

    return usage


def _patch_s3(monkeypatch) -> None:  # noqa: ANN001
    from app.services import s3_audio

    monkeypatch.setattr(s3_audio, "put_object_bytes", lambda **kwargs: None)
    monkeypatch.setattr(
        s3_audio, "object_key_for_clip", lambda **kwargs: "quota-user/clip.m4a"
    )
    monkeypatch.setattr(s3_audio, "delete_object", lambda **kwargs: None)


def _patch_asr(monkeypatch, duration: float) -> None:  # noqa: ANN001
    from app.routes import _helpers

    monkeypatch.setattr(
        _helpers,
        "transcribe_bytes",
        lambda *args, **kwargs: ("hello", {"duration": duration, "model": "test-model"}),
    )


def test_deposit_is_released_after_recording_actual_minutes(
    client, app, monkeypatch  # noqa: ANN001
):
    usage = _install_real_usage(app, minutes=10)
    _patch_s3(monkeypatch)
    _patch_asr(monkeypatch, 120.0)

    response = client.post("/api/transcribe", data=b"x" * 2000, headers=AUDIO_HEADERS)

    assert response.status_code == 200
    # 2 minutes recorded, not 3 (2 + the 1-minute deposit).
    assert usage.get_current_usage("quota-user").transcription_minutes_used == 2.0


def test_failed_transcription_does_not_keep_the_deposit(
    client, app, monkeypatch  # noqa: ANN001
):
    from app.routes import _helpers

    usage = _install_real_usage(app, minutes=10)
    _patch_s3(monkeypatch)
    monkeypatch.setattr(
        _helpers,
        "transcribe_bytes",
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("bad audio")),
    )

    response = client.post("/api/transcribe", data=b"x" * 2000, headers=AUDIO_HEADERS)

    assert response.status_code == 400
    assert usage.get_current_usage("quota-user").transcription_minutes_used == 0.0


def test_categorization_degrades_when_ai_quota_is_exhausted(
    client, app, monkeypatch  # noqa: ANN001
):
    usage = _install_real_usage(app, minutes=10, ai_calls=0)
    _patch_s3(monkeypatch)
    _patch_asr(monkeypatch, 30.0)

    calls: list[int] = []
    monkeypatch.setattr(
        app.extensions["services"].categorizer,
        "categorize",
        lambda *args, **kwargs: calls.append(1),
    )

    response = client.post("/api/transcribe", data=b"x" * 2000, headers=AUDIO_HEADERS)

    assert response.status_code == 200
    payload = response.get_json()
    # The note is still saved, with the safe fallback folder.
    assert payload["categorization"]["folder_path"] == "inbox"
    assert payload["categorization"]["note_id"]
    # The paid categorization call was skipped and the abandoned reservation
    # was given back.
    assert calls == []
    assert usage.get_current_usage("quota-user").ai_calls_used == 0


def test_meal_transcription_blocks_before_asr_when_ai_quota_is_exhausted(
    client, app, monkeypatch  # noqa: ANN001
):
    from app.routes import _helpers

    usage = _install_real_usage(app, minutes=10, ai_calls=0)
    monkeypatch.setattr(
        _helpers,
        "transcribe_bytes",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("ASR must not run without extraction quota")
        ),
    )

    response = client.post(
        "/api/meals/transcribe", data=b"x" * 2000, headers=AUDIO_HEADERS
    )

    assert response.status_code == 429
    assert response.get_json()["quota"]["service"] == "ai_calls"
    # The transcription deposit taken by the decorator was released.
    assert usage.get_current_usage("quota-user").transcription_minutes_used == 0.0
