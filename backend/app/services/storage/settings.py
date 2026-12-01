"""Settings, digests, ask history, and feedback storage mixin."""

from __future__ import annotations

import json
from datetime import datetime
from uuid import uuid4

from sqlalchemy import desc
from sqlalchemy.exc import IntegrityError

from ...database import AskHistory as AskHistoryORM
from ...database import Digest as DigestORM
from ...database import Feedback as FeedbackORM
from ...database import ProblemReport as ProblemReportORM
from ...database import UserSettings as UserSettingsORM
from ..models import AskHistory as AskHistoryDTO
from ..models import Digest as DigestDTO
from ..models import FeedbackResponse as FeedbackDTO
from ..models import UserSettings as UserSettingsDTO


def _deserialize_languages(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item).strip().lower() for item in parsed if str(item).strip()]


def _serialize_languages(languages: list[str] | None) -> str | None:
    if not languages:
        return None
    cleaned: list[str] = []
    for language in languages:
        code = str(language).strip().lower()
        if code and code not in cleaned:
            cleaned.append(code)
    return json.dumps(cleaned) if cleaned else None


def _user_settings_to_dto(settings: UserSettingsORM) -> UserSettingsDTO:
    return UserSettingsDTO(
        id=settings.id,
        user_id=settings.user_id,
        auto_accept_todos=settings.auto_accept_todos,
        transcription_languages=_deserialize_languages(settings.transcription_languages),
        created_at=settings.created_at,
        updated_at=settings.updated_at,
    )


class SettingsStorageMixin:
    """User settings, digests, ask history, and feedback operations."""

    # -----------------------------------------------------------------------
    # User settings
    # -----------------------------------------------------------------------

    def get_user_settings(self, user_id: str) -> UserSettingsDTO:
        with self._session_scope() as session:
            settings = (
                session.query(UserSettingsORM)
                .filter(UserSettingsORM.user_id == user_id)
                .one_or_none()
            )
            if settings:
                return _user_settings_to_dto(settings)

            settings_id = str(uuid4())
            now = datetime.utcnow()
            new_settings = UserSettingsORM(
                id=settings_id,
                user_id=user_id,
                auto_accept_todos=False,
                transcription_languages=None,
                created_at=now,
                updated_at=now,
            )
            try:
                session.add(new_settings)
                session.flush()
            except IntegrityError:
                # A concurrent first read created the row; use the winner
                # instead of returning 500. The context manager rolls back.
                session.rollback()
                winner = (
                    session.query(UserSettingsORM)
                    .filter(UserSettingsORM.user_id == user_id)
                    .one_or_none()
                )
                if winner is None:
                    raise
                return _user_settings_to_dto(winner)
            return _user_settings_to_dto(new_settings)

    def update_user_settings(
        self,
        user_id: str,
        *,
        auto_accept_todos: bool | None = None,
        transcription_languages: list[str] | None = None,
    ) -> UserSettingsDTO:
        with self._session_scope() as session:
            settings = (
                session.query(UserSettingsORM)
                .filter(UserSettingsORM.user_id == user_id)
                .one_or_none()
            )
            now = datetime.utcnow()

            if not settings:
                settings = UserSettingsORM(
                    id=str(uuid4()),
                    user_id=user_id,
                    auto_accept_todos=auto_accept_todos if auto_accept_todos is not None else False,
                    transcription_languages=_serialize_languages(transcription_languages),
                    created_at=now,
                    updated_at=now,
                )
                session.add(settings)
            else:
                if auto_accept_todos is not None:
                    settings.auto_accept_todos = auto_accept_todos
                if transcription_languages is not None:
                    settings.transcription_languages = _serialize_languages(
                        transcription_languages
                    )
                settings.updated_at = now
                session.add(settings)

            return _user_settings_to_dto(settings)

    # -----------------------------------------------------------------------
    # Digests
    # -----------------------------------------------------------------------

    def save_digest(self, user_id: str, content: str) -> str:
        digest_id = str(uuid4())
        now = datetime.utcnow()
        db_digest = DigestORM(
            id=digest_id,
            user_id=user_id,
            content=content,
            created_at=now,
        )

        with self._session_scope() as session:
            session.add(db_digest)

        return digest_id

    def list_digests(self, user_id: str, limit: int = 50, offset: int = 0) -> list[DigestDTO]:
        with self._session_scope() as session:
            digests = (
                session.query(DigestORM)
                .filter(DigestORM.user_id == user_id)
                .order_by(desc(DigestORM.created_at))
                .offset(max(offset, 0))
                .limit(max(1, limit))
                .all()
            )
            return [
                DigestDTO(
                    id=d.id,
                    user_id=d.user_id,
                    content=d.content,
                    created_at=d.created_at,
                )
                for d in digests
            ]

    def count_digests(self, user_id: str) -> int:
        """Total digests for pagination; the list page alone is not a count."""
        with self._session_scope() as session:
            return int(
                session.query(DigestORM).filter(DigestORM.user_id == user_id).count()
            )

    def get_digest(self, user_id: str, digest_id: str) -> DigestDTO | None:
        with self._session_scope() as session:
            d = (
                session.query(DigestORM)
                .filter(DigestORM.user_id == user_id, DigestORM.id == digest_id)
                .one_or_none()
            )
            if not d:
                return None
            return DigestDTO(id=d.id, user_id=d.user_id, content=d.content, created_at=d.created_at)

    def delete_digest(self, user_id: str, digest_id: str) -> bool:
        with self._session_scope() as session:
            result = (
                session.query(DigestORM)
                .filter(DigestORM.user_id == user_id, DigestORM.id == digest_id)
                .delete(synchronize_session=False)
            )
            return result > 0

    # -----------------------------------------------------------------------
    # Ask history
    # -----------------------------------------------------------------------

    def save_ask_history(
        self,
        user_id: str,
        query: str,
        query_plan_json: str,
        answer_markdown: str,
        cited_note_ids_json: str,
        source_scores_json: str | None = None,
    ) -> str:
        ask_id = str(uuid4())
        now = datetime.utcnow()
        row = AskHistoryORM(
            id=ask_id,
            user_id=user_id,
            query=query,
            query_plan_json=query_plan_json,
            answer_markdown=answer_markdown,
            cited_note_ids_json=cited_note_ids_json,
            source_scores_json=source_scores_json,
            created_at=now,
        )
        with self._session_scope() as session:
            session.add(row)
        return ask_id

    def list_ask_history(
        self,
        user_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> list[AskHistoryDTO]:
        with self._session_scope() as session:
            rows = (
                session.query(AskHistoryORM)
                .filter(AskHistoryORM.user_id == user_id)
                .order_by(desc(AskHistoryORM.created_at))
                .offset(max(offset, 0))
                .limit(max(1, limit))
                .all()
            )
            return [
                AskHistoryDTO(
                    id=r.id,
                    user_id=r.user_id,
                    query=r.query,
                    query_plan_json=r.query_plan_json,
                    answer_markdown=r.answer_markdown,
                    cited_note_ids_json=r.cited_note_ids_json,
                    source_scores_json=r.source_scores_json,
                    created_at=r.created_at,
                )
                for r in rows
            ]

    def count_ask_history(self, user_id: str) -> int:
        """Total ask-history rows for pagination."""
        with self._session_scope() as session:
            return int(
                session.query(AskHistoryORM).filter(AskHistoryORM.user_id == user_id).count()
            )

    def get_ask_history(self, user_id: str, ask_id: str) -> AskHistoryDTO | None:
        with self._session_scope() as session:
            r = (
                session.query(AskHistoryORM)
                .filter(AskHistoryORM.user_id == user_id, AskHistoryORM.id == ask_id)
                .one_or_none()
            )
            if not r:
                return None
            return AskHistoryDTO(
                id=r.id,
                user_id=r.user_id,
                query=r.query,
                query_plan_json=r.query_plan_json,
                answer_markdown=r.answer_markdown,
                cited_note_ids_json=r.cited_note_ids_json,
                source_scores_json=r.source_scores_json,
                created_at=r.created_at,
            )

    def delete_ask_history(self, user_id: str, ask_id: str) -> bool:
        with self._session_scope() as session:
            result = (
                session.query(AskHistoryORM)
                .filter(AskHistoryORM.user_id == user_id, AskHistoryORM.id == ask_id)
                .delete(synchronize_session=False)
            )
            return result > 0

    # -----------------------------------------------------------------------
    # Feedback
    # -----------------------------------------------------------------------

    def create_feedback(
        self,
        user_id: str,
        feedback_type: str,
        title: str,
        description: str | None = None,
        rating: int | None = None,
    ) -> FeedbackDTO:
        feedback_id = str(uuid4())
        now = datetime.utcnow()

        feedback = FeedbackORM(
            id=feedback_id,
            user_id=user_id,
            feedback_type=feedback_type,
            title=title,
            description=description,
            rating=rating,
            email_sent=False,
            created_at=now,
        )

        with self._session_scope() as session:
            session.add(feedback)

        return FeedbackDTO(
            id=feedback_id,
            user_id=user_id,
            feedback_type=feedback_type,
            title=title,
            description=description,
            rating=rating,
            created_at=now,
        )

    def list_feedback(
        self,
        user_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> list[FeedbackDTO]:
        with self._session_scope() as session:
            rows = (
                session.query(FeedbackORM)
                .filter(FeedbackORM.user_id == user_id)
                .order_by(desc(FeedbackORM.created_at))
                .offset(max(offset, 0))
                .limit(max(limit, 1))
                .all()
            )
            return [
                FeedbackDTO(
                    id=f.id,
                    user_id=f.user_id,
                    feedback_type=f.feedback_type,
                    title=f.title,
                    description=f.description,
                    rating=f.rating,
                    created_at=f.created_at,
                )
                for f in rows
            ]

    def count_feedback_since(self, user_id: str, since: datetime) -> int:
        """Count a user's feedback rows created at or after ``since``."""
        with self._session_scope() as session:
            return (
                session.query(FeedbackORM)
                .filter(
                    FeedbackORM.user_id == user_id,
                    FeedbackORM.created_at >= since,
                )
                .count()
            )

    def mark_feedback_email_sent(self, feedback_id: str) -> bool:
        with self._session_scope() as session:
            feedback = (
                session.query(FeedbackORM)
                .filter(FeedbackORM.id == feedback_id)
                .one_or_none()
            )
            if not feedback:
                return False
            feedback.email_sent = True
            session.add(feedback)
            return True

    # -----------------------------------------------------------------------
    # Problem reports
    # -----------------------------------------------------------------------

    def create_problem_report(
        self,
        *,
        user_id: str | None,
        message: str | None,
        page: str | None,
        contact_email: str | None,
        ip: str | None,
        user_agent: str | None,
    ) -> str:
        """Commit a problem report and return its id.

        This must succeed before the caller acknowledges the report, so the
        row is written before any best-effort notification is attempted.
        """
        report_id = str(uuid4())
        report = ProblemReportORM(
            id=report_id,
            user_id=user_id,
            message=message,
            page=page,
            contact_email=contact_email,
            ip=ip,
            user_agent=user_agent,
            status="new",
            created_at=datetime.utcnow(),
        )

        with self._session_scope() as session:
            session.add(report)

        return report_id

    def mark_problem_report_notified(self, report_id: str) -> bool:
        with self._session_scope() as session:
            report = (
                session.query(ProblemReportORM)
                .filter(ProblemReportORM.id == report_id)
                .one_or_none()
            )
            if not report:
                return False
            report.notified_at = datetime.utcnow()
            session.add(report)
            return True

    def list_problem_reports(
        self,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
    ) -> list[dict]:
        """List reports for administrator triage (no user scoping by design)."""
        with self._session_scope() as session:
            query = session.query(ProblemReportORM)
            if status:
                query = query.filter(ProblemReportORM.status == status)
            rows = (
                query.order_by(desc(ProblemReportORM.created_at))
                .offset(max(offset, 0))
                .limit(max(limit, 1))
                .all()
            )
            return [
                {
                    "id": row.id,
                    "user_id": row.user_id,
                    "message": row.message,
                    "page": row.page,
                    "contact_email": row.contact_email,
                    "ip": row.ip,
                    "user_agent": row.user_agent,
                    "status": row.status,
                    "notified_at": row.notified_at.isoformat()
                    if row.notified_at
                    else None,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ]
