"""Tests for monthly usage counters and quota enforcement."""

from __future__ import annotations

from sqlalchemy.orm import sessionmaker

from app.database import TokenUsage, UsageCounter
from app.services.storage import NoteStorage
from app.services.usage_tracking import UsageTrackingService


def _service(tmp_path) -> tuple[UsageTrackingService, NoteStorage]:
    storage = NoteStorage(db_path=tmp_path / "usage.db")
    factory = sessionmaker(
        bind=storage.engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
        future=True,
    )
    return UsageTrackingService(session_factory=factory), storage


def test_record_usage_increments_counters(tmp_path):
    service, storage = _service(tmp_path)

    service.record_usage(
        user_id="user-a",
        service_type="transcription",
        model="gpt-transcribe",
        audio_seconds=120,
    )
    service.record_usage(
        user_id="user-a",
        service_type="chat",
        model="gpt-6-luna",
        prompt_tokens=100,
        completion_tokens=50,
    )

    usage = service.get_current_usage("user-a")
    assert usage.transcription_minutes_used == 2.0
    assert usage.ai_calls_used == 1
    assert usage.estimated_cost_usd >= 0

    with storage._session_scope() as session:
        counters = {row.service_type: row for row in session.query(UsageCounter).all()}
    assert counters["transcription"].units == 2.0
    assert counters["chat"].units == 1.0

    # A second transcription increments, it does not replace.
    service.record_usage(
        user_id="user-a",
        service_type="transcription",
        model="gpt-transcribe",
        audio_seconds=60,
    )
    assert service.get_current_usage("user-a").transcription_minutes_used == 3.0


def test_counters_are_user_scoped(tmp_path):
    service, _ = _service(tmp_path)
    service.record_usage(
        user_id="user-a",
        service_type="transcription",
        model="gpt-transcribe",
        audio_seconds=60,
    )

    assert service.get_current_usage("user-a").transcription_minutes_used == 1.0
    assert service.get_current_usage("user-b").transcription_minutes_used == 0.0


def test_quota_blocks_at_limit_and_warns_at_eighty_percent(tmp_path):
    service, _ = _service(tmp_path)
    quota = service.get_or_create_quota("user-a")
    quota.transcription_minutes_limit = 10
    with service._get_session() as session:
        session.merge(quota)

    service.record_usage(
        user_id="user-a",
        service_type="transcription",
        model="gpt-transcribe",
        audio_seconds=8 * 60,
    )
    warning = service.check_quota("user-a", "transcription")
    assert warning.allowed is True
    assert warning.warning is True

    service.record_usage(
        user_id="user-a",
        service_type="transcription",
        model="gpt-transcribe",
        audio_seconds=2 * 60,
    )
    blocked = service.check_quota("user-a", "transcription")
    assert blocked.allowed is False
    assert blocked.used == 10.0


def test_falls_back_to_token_usage_when_counters_are_absent(tmp_path):
    service, storage = _service(tmp_path)
    with storage._session_scope() as session:
        session.add(
            TokenUsage(
                id="legacy-1",
                user_id="legacy-user",
                service_type="transcription",
                model="gpt-transcribe",
                audio_duration_seconds=180,
                estimated_cost_usd=0.02,
            )
        )

    usage = service.get_current_usage("legacy-user")
    assert usage.transcription_minutes_used == 3.0


def _set_ai_limit(service, user_id: str, limit: int) -> None:
    from app.database import UsageQuota

    service.get_or_create_quota(user_id)
    with service._get_session() as session:
        row = (
            session.query(UsageQuota)
            .filter(UsageQuota.user_id == user_id)
            .one()
        )
        row.ai_calls_limit = limit


def test_reserve_ai_call_blocks_at_the_limit(tmp_path):
    service, _ = _service(tmp_path)
    _set_ai_limit(service, "user-a", 2)

    assert service.reserve_ai_call("user-a", "chat").allowed is True
    assert service.reserve_ai_call("user-a", "chat").allowed is True

    blocked = service.reserve_ai_call("user-a", "chat")
    assert blocked.allowed is False
    assert blocked.used == 2
    # The rejected attempt is given back: the counter never exceeds the limit.
    assert service.get_current_usage("user-a").ai_calls_used == 2


def test_record_usage_after_reservation_does_not_double_count(tmp_path):
    service, storage = _service(tmp_path)
    _set_ai_limit(service, "user-a", 10)

    assert service.reserve_ai_call("user-a", "chat").allowed is True
    service.record_usage(
        user_id="user-a",
        service_type="chat",
        model="gpt-6-luna",
        prompt_tokens=1000,
        completion_tokens=500,
        count_toward_quota=False,
    )

    usage = service.get_current_usage("user-a")
    assert usage.ai_calls_used == 1
    # Cost is still accumulated even though the unit was pre-charged.
    assert usage.estimated_cost_usd > 0

    with storage._session_scope() as session:
        rows = session.query(TokenUsage).all()
    assert len(rows) == 1


def test_refund_ai_call_returns_the_reservation(tmp_path):
    service, _ = _service(tmp_path)
    _set_ai_limit(service, "user-a", 10)

    service.reserve_ai_call("user-a", "chat")
    assert service.get_current_usage("user-a").ai_calls_used == 1

    service.refund_ai_call("user-a", "chat")
    assert service.get_current_usage("user-a").ai_calls_used == 0

    # Refunding an empty counter is a no-op, never negative.
    service.refund_ai_call("user-a", "chat")
    assert service.get_current_usage("user-a").ai_calls_used == 0


def _set_transcription_limit(service, user_id: str, limit: float) -> None:
    from app.database import UsageQuota

    service.get_or_create_quota(user_id)
    with service._get_session() as session:
        row = (
            session.query(UsageQuota)
            .filter(UsageQuota.user_id == user_id)
            .one()
        )
        row.transcription_minutes_limit = limit


def test_transcription_deposit_blocks_and_adjusts(tmp_path):
    service, _ = _service(tmp_path)
    _set_transcription_limit(service, "user-a", 5)

    reserved = service.reserve_transcription_minutes("user-a", 1.0)
    assert reserved.allowed is True
    assert reserved.used == 1.0

    service.adjust_transcription_minutes("user-a", -1.0)
    assert service.get_current_usage("user-a").transcription_minutes_used == 0.0

    # A release larger than the balance is clamped, never negative.
    service.adjust_transcription_minutes("user-a", -10.0)
    assert service.get_current_usage("user-a").transcription_minutes_used == 0.0


def test_transcription_deposit_requires_a_minute_of_headroom(tmp_path):
    """A deposit-first gate counts as "one more minute must fit"."""
    service, _ = _service(tmp_path)
    _set_transcription_limit(service, "user-a", 1)
    service.record_usage(
        user_id="user-a",
        service_type="transcription",
        model="gpt-transcribe",
        audio_seconds=60,
    )

    blocked = service.reserve_transcription_minutes("user-a", 1.0)

    assert blocked.allowed is False
    assert blocked.used == 1.0
    # The rejected deposit is given back.
    assert service.get_current_usage("user-a").transcription_minutes_used == 1.0


def test_record_usage_persists_latency(tmp_path):
    service, storage = _service(tmp_path)

    service.record_usage(
        user_id="user-a",
        service_type="chat",
        model="gpt-6-luna",
        prompt_tokens=10,
        completion_tokens=5,
        latency_ms=842.5,
    )

    with storage._session_scope() as session:
        row = session.query(TokenUsage).filter_by(user_id="user-a").one()
        assert row.latency_ms == 842.5
        assert row.total_tokens == 15


def test_record_usage_without_latency_is_null(tmp_path):
    service, storage = _service(tmp_path)

    service.record_usage(
        user_id="user-b",
        service_type="chat",
        model="gpt-6-luna",
        prompt_tokens=1,
        completion_tokens=1,
    )

    with storage._session_scope() as session:
        row = session.query(TokenUsage).filter_by(user_id="user-b").one()
        assert row.latency_ms is None


class _EmbeddingResponse:
    class _Usage:
        prompt_tokens = 12
        total_tokens = 12

    def __init__(self):
        from types import SimpleNamespace

        self.data = [SimpleNamespace(embedding=[0.1, 0.2, 0.3])]
        self.usage = self._Usage()


class _EmbeddingClient:
    class _Embeddings:
        def create(self, **kwargs):
            return _EmbeddingResponse()

    def __init__(self):
        self.embeddings = self._Embeddings()


def test_note_embedding_records_usage(tmp_path):
    from app.services.embeddings import EmbeddingsService

    service, storage = _service(tmp_path)
    embeddings = EmbeddingsService(client=_EmbeddingClient(), model="text-embedding-3-small")

    ok = embeddings.upsert_for_note(
        storage,
        "user-embed",
        "note-1",
        title="Title",
        content="Body",
        tags=["t"],
        usage_tracking=service,
        endpoint="/api/notes",
    )

    assert ok is True
    with storage._session_scope() as session:
        row = (
            session.query(TokenUsage)
            .filter_by(user_id="user-embed", service_type="embedding")
            .one()
        )
    assert row.total_tokens == 12
    assert row.latency_ms is not None
    assert row.estimated_cost_usd >= 0
