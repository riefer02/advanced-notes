"""Embedding storage mixin: note/meal/vinyl embeddings and semantic search."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import bindparam, cast, desc, or_, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError

from ...config import Config
from ...database import MealEmbedding as MealEmbeddingORM
from ...database import Note as NoteORM
from ...database import NoteEmbedding as NoteEmbeddingORM
from ...database import VinylEmbedding as VinylEmbeddingORM
from ...lib.clock import utc_now
from ...lib.vectors import vector_from_json
from .engine import insert_for_session


class EmbeddingStorageMixin:
    """Embedding CRUD, semantic search, and hybrid retrieval operations."""

    def upsert_note_embedding(
        self,
        user_id: str,
        note_id: str,
        embedding_model: str,
        content_hash: str,
        embedding_value: str,
    ) -> None:
        with self._session_scope() as session:
            self._upsert_note_embedding_in_session(
                session, user_id, note_id, embedding_model, content_hash, embedding_value
            )

    @staticmethod
    def _upsert_note_embedding_in_session(
        session, user_id: str, note_id: str, embedding_model: str, content_hash: str, embedding_value: str
    ) -> None:
        now = utc_now()
        values = {"content_hash": content_hash, "embedding": embedding_value, "updated_at": now}
        statement = insert_for_session(session, NoteEmbeddingORM).values(
            id=str(uuid4()), user_id=user_id, note_id=note_id,
            embedding_model=embedding_model, created_at=now, **values,
        )
        session.execute(statement.on_conflict_do_update(
            index_elements=[
                NoteEmbeddingORM.user_id, NoteEmbeddingORM.note_id, NoteEmbeddingORM.embedding_model
            ],
            set_=values,
        ))

    def get_note_embedding(
        self, user_id: str, note_id: str, embedding_model: str
    ) -> Mapping[str, Any] | None:
        with self._session_scope() as session:
            row = (
                session.query(NoteEmbeddingORM)
                .filter(
                    NoteEmbeddingORM.user_id == user_id,
                    NoteEmbeddingORM.note_id == note_id,
                    NoteEmbeddingORM.embedding_model == embedding_model,
                )
                .one_or_none()
            )
            if not row:
                return None
            return {
                "note_id": row.note_id,
                "embedding_model": row.embedding_model,
                "content_hash": row.content_hash,
                "embedding": row.embedding,
            }

    def _parse_embedding(self, value: Any) -> list[float]:
        if value is None:
            return []
        if isinstance(value, list):
            return [float(x) for x in value]
        if isinstance(value, (bytes, bytearray)):
            value = value.decode()
        if isinstance(value, str):
            s = value.strip()
            if s.startswith("[") and (s.endswith("]") or s.endswith("]::vector")):
                parsed = vector_from_json(s)
                if parsed:
                    return parsed
                inner = s.strip("[]")
                if not inner:
                    return []
                try:
                    return [float(x) for x in inner.split(",")]
                except Exception:
                    return []
            return vector_from_json(s)
        return []

    def semantic_search(
        self,
        user_id: str,
        query_embedding_literal: str,
        limit: int = 50,
        candidate_note_ids: list[str] | None = None,
        embedding_model: str | None = None,
        max_candidates: int | None = None,
    ) -> list[Mapping[str, Any]]:
        # Default resolved here so the model name lives in Config, not a default.
        embedding_model = embedding_model or Config.OPENAI_EMBEDDING_MODEL
        limit = max(1, limit)
        if self.dialect == "postgresql":
            where_extra = ""
            params: dict[str, Any] = {
                "user_id": user_id,
                "embedding_model": embedding_model,
                "qvec": query_embedding_literal,
                "limit": limit,
            }
            if candidate_note_ids:
                where_extra = " AND note_id IN :note_ids"
                params["note_ids"] = candidate_note_ids

            sql = text(
                f"""
                SELECT note_id,
                       (1.0 / (1.0 + (embedding <=> ((:qvec)::vector)))) AS score
                FROM note_embeddings
                WHERE user_id = :user_id
                  AND embedding_model = :embedding_model
                  {where_extra}
                ORDER BY embedding <=> ((:qvec)::vector)
                LIMIT :limit
                """
            )
            if candidate_note_ids:
                sql = sql.bindparams(bindparam("note_ids", expanding=True))

            with self._session_scope() as session:
                # Filtered HNSW search can lose recall as the global index
                # grows: approximate neighbors are found before the user
                # filter. Relaxed iterative scan keeps scanning until enough
                # rows survive the filter. Both settings are transaction-local
                # and may not exist on older pgvector, so use a savepoint so a
                # failure cannot abort the search transaction.
                savepoint = session.begin_nested()
                try:
                    session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
                    session.execute(text("SET LOCAL hnsw.ef_search = 100"))
                    savepoint.commit()
                except Exception:  # noqa: BLE001 - older pgvector
                    savepoint.rollback()
                rows = session.execute(sql, params).mappings().all()
            return [{"note_id": r["note_id"], "score": float(r["score"] or 0.0)} for r in rows]

        # SQLite fallback: score a bounded set of recent embeddings in Python.
        # There is no ANN index here, so an unbounded scan is O(notes x dims)
        # per question and grows without limit; keep the newest rows in scope.
        scan_limit = max(1, int(max_candidates or Config.SQLITE_SEMANTIC_SCAN_LIMIT))
        with self._session_scope() as session:
            query = session.query(NoteEmbeddingORM).filter(
                NoteEmbeddingORM.user_id == user_id,
                NoteEmbeddingORM.embedding_model == embedding_model,
            )
            if candidate_note_ids:
                query = query.filter(NoteEmbeddingORM.note_id.in_(candidate_note_ids))
            rows = (
                query.order_by(desc(NoteEmbeddingORM.updated_at))
                .limit(scan_limit)
                .all()
            )

        q_vec = self._parse_embedding(query_embedding_literal)
        if not q_vec:
            return []

        from ...lib.vectors import cosine_similarity, normalize_similarity

        scored = []
        for row in rows:
            vec = self._parse_embedding(row.embedding)
            sim = normalize_similarity(cosine_similarity(q_vec, vec))
            scored.append({"note_id": row.note_id, "score": float(sim)})

        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:limit]

    def _semantic_search_embeddings(
        self,
        *,
        model,
        id_column: str,
        table: str,
        user_id: str,
        query_embedding_literal: str,
        limit: int,
        embedding_model: str | None,
    ) -> list[Mapping[str, Any]]:
        """Rank one embedding table for a user, using ANN on Postgres."""
        embedding_model = embedding_model or Config.OPENAI_EMBEDDING_MODEL
        limit = max(1, limit)

        if self.dialect == "postgresql":
            sql = text(
                f"""
                SELECT {id_column},
                       (1.0 / (1.0 + (embedding <=> ((:qvec)::vector)))) AS score
                FROM {table}
                WHERE user_id = :user_id
                  AND embedding_model = :embedding_model
                ORDER BY embedding <=> ((:qvec)::vector)
                LIMIT :limit
                """
            )
            params = {
                "user_id": user_id,
                "embedding_model": embedding_model,
                "qvec": query_embedding_literal,
                "limit": limit,
            }
            with self._session_scope() as session:
                rows = session.execute(sql, params).mappings().all()
            return [
                {id_column: row[id_column], "score": float(row["score"] or 0.0)}
                for row in rows
            ]

        # SQLite: bounded scan of the newest embeddings in this table.
        scan_limit = max(1, int(Config.SQLITE_SEMANTIC_SCAN_LIMIT))
        with self._session_scope() as session:
            rows = (
                session.query(model)
                .filter(
                    model.user_id == user_id,
                    model.embedding_model == embedding_model,
                )
                .order_by(desc(model.updated_at))
                .limit(scan_limit)
                .all()
            )

        q_vec = self._parse_embedding(query_embedding_literal)
        if not q_vec:
            return []

        from ...lib.vectors import cosine_similarity, normalize_similarity

        scored = []
        for row in rows:
            vec = self._parse_embedding(row.embedding)
            sim = normalize_similarity(cosine_similarity(q_vec, vec))
            scored.append({id_column: getattr(row, id_column), "score": float(sim)})
        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored[:limit]

    def semantic_search_meals(
        self,
        user_id: str,
        query_embedding_literal: str,
        limit: int = 8,
        embedding_model: str | None = None,
    ) -> list[Mapping[str, Any]]:
        """Return meal entries whose stored embedding is closest to the query."""
        return self._semantic_search_embeddings(
            model=MealEmbeddingORM,
            id_column="meal_entry_id",
            table="meal_embeddings",
            user_id=user_id,
            query_embedding_literal=query_embedding_literal,
            limit=limit,
            embedding_model=embedding_model,
        )

    def semantic_search_vinyl(
        self,
        user_id: str,
        query_embedding_literal: str,
        limit: int = 8,
        embedding_model: str | None = None,
    ) -> list[Mapping[str, Any]]:
        """Return vinyl records whose stored embedding is closest to the query."""
        return self._semantic_search_embeddings(
            model=VinylEmbeddingORM,
            id_column="vinyl_record_id",
            table="vinyl_embeddings",
            user_id=user_id,
            query_embedding_literal=query_embedding_literal,
            limit=limit,
            embedding_model=embedding_model,
        )

    def _date_range_to_datetimes(
        self, start_date: str | None, end_date: str | None
    ) -> tuple[datetime | None, datetime | None]:
        if not start_date and not end_date:
            return None, None

        def to_start(d: str) -> datetime | None:
            try:
                return datetime.fromisoformat(d).replace(hour=0, minute=0, second=0, microsecond=0)
            except Exception:
                return None

        def to_end(d: str) -> datetime | None:
            try:
                return datetime.fromisoformat(d).replace(
                    hour=23, minute=59, second=59, microsecond=999999
                )
            except Exception:
                return None

        return (
            to_start(start_date) if start_date else None,
            to_end(end_date) if end_date else None,
        )

    def _filter_candidate_note_ids(
        self,
        user_id: str,
        folder_paths: list[str] | None = None,
        include_tags: list[str] | None = None,
        exclude_tags: list[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        max_candidates: int = 5000,
    ) -> list[str] | None:
        folder_paths = [p for p in (folder_paths or []) if p]
        include_tags = [t for t in (include_tags or []) if t]
        exclude_tags = [t for t in (exclude_tags or []) if t]

        start_dt, end_dt = self._date_range_to_datetimes(start_date, end_date)

        any_filter = bool(folder_paths or include_tags or exclude_tags or start_dt or end_dt)
        if not any_filter:
            return None

        with self._session_scope() as session:
            query = session.query(NoteORM.id).filter(
                NoteORM.user_id == user_id,
                NoteORM.deleted_at.is_(None),
                NoteORM.archived_at.is_(None),
            )

            if start_dt is not None:
                query = query.filter(NoteORM.created_at >= start_dt)
            if end_dt is not None:
                query = query.filter(NoteORM.created_at <= end_dt)

            if folder_paths:
                folder_clauses = [self._folder_filter_clause(p) for p in folder_paths]
                query = query.filter(or_(*folder_clauses))

            if include_tags:
                if self.dialect == "postgresql":
                    include_any = [
                        cast(NoteORM.tags, JSONB).op("@>")(json.dumps([tag]))
                        for tag in include_tags
                    ]
                    query = query.filter(or_(*include_any))
                else:
                    include_any = [NoteORM.tags.like(f'%"{tag}"%') for tag in include_tags]
                    query = query.filter(or_(*include_any))

            if exclude_tags:
                if self.dialect == "postgresql":
                    exclude_any = [
                        cast(NoteORM.tags, JSONB).op("@>")(json.dumps([tag]))
                        for tag in exclude_tags
                    ]
                    query = query.filter(~or_(*exclude_any))
                else:
                    exclude_any = [NoteORM.tags.like(f'%"{tag}"%') for tag in exclude_tags]
                    query = query.filter(~or_(*exclude_any))

            rows = query.limit(max(1, max_candidates)).all()
            return [note_id for (note_id,) in rows]

    def retrieve_for_question(
        self,
        user_id: str,
        *,
        fts_query: str,
        query_embedding_literal: str | None,
        folder_paths: list[str] | None = None,
        include_tags: list[str] | None = None,
        exclude_tags: list[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 12,
        embedding_model: str | None = None,
    ) -> list[Mapping[str, Any]]:
        embedding_model = embedding_model or Config.OPENAI_EMBEDDING_MODEL
        limit = max(1, min(limit, 50))
        candidate_ids = self._filter_candidate_note_ids(
            user_id=user_id,
            folder_paths=folder_paths,
            include_tags=include_tags,
            exclude_tags=exclude_tags,
            start_date=start_date,
            end_date=end_date,
        )

        semantic_k = min(200, limit * 5)
        fts_k = min(200, limit * 5)

        semantic_scores: dict[str, float] = {}
        if query_embedding_literal:
            semantic_hits = self.semantic_search(
                user_id=user_id,
                query_embedding_literal=query_embedding_literal,
                limit=semantic_k,
                candidate_note_ids=candidate_ids,
                embedding_model=embedding_model,
            )
            for hit in semantic_hits:
                score = float(hit.get("score") or 0.0)
                if math.isfinite(score):
                    semantic_scores[hit["note_id"]] = score

        fts_results = self.search_notes(user_id, fts_query, limit=fts_k)

        fts_scores: dict[str, float] = {}
        if fts_results:
            if self.dialect == "sqlite":
                for r in fts_results:
                    fts_scores[r.note.id] = 1.0 / (1.0 + float(r.rank or 0.0))
            else:
                max_rank = max(float(r.rank or 0.0) for r in fts_results) or 1.0
                for r in fts_results:
                    fts_scores[r.note.id] = float(r.rank or 0.0) / max_rank

        note_ids = set(semantic_scores.keys()) | set(fts_scores.keys())
        if candidate_ids is not None:
            note_ids &= set(candidate_ids)

        def blended(nid: str) -> float:
            f = fts_scores.get(nid, 0.0)
            score = f if not semantic_scores else 0.65 * semantic_scores.get(nid, 0.0) + 0.35 * f
            return score if math.isfinite(score) else 0.0

        ranked_ids = sorted(note_ids, key=blended, reverse=True)
        # Cap the body fetch; visibility filtering can drop a few, so keep a
        # small margin instead of materializing up to 400 full notes.
        ranked_ids = ranked_ids[: max(limit * 3, limit)]
        notes = self.get_notes_by_ids(user_id, ranked_ids)
        note_by_id = {n.id: n for n in notes}
        ranked_ids = [nid for nid in ranked_ids if nid in note_by_id][:limit]

        fts_snippets = {r.note.id: r.snippet for r in fts_results}

        results: list[Mapping[str, Any]] = []
        for nid in ranked_ids:
            note = note_by_id.get(nid)
            if not note:
                continue
            snippet = fts_snippets.get(nid)
            if not snippet:
                snippet = (note.content or "")[:220]
            results.append(
                {
                    "note": note,
                    "snippet": snippet,
                    "score": blended(nid),
                    "semantic_score": semantic_scores.get(nid, 0.0),
                    "fts_score": fts_scores.get(nid, 0.0),
                }
            )
        return results

    # -----------------------------------------------------------------------
    # Meal embeddings
    # -----------------------------------------------------------------------

    def _update_embedding_row(
        self,
        model,
        filters,
        content_hash: str,
        embedding_value: str,
        now: datetime,
    ) -> None:
        with self._session_scope() as session:
            session.query(model).filter(*filters).update(
                {
                    "content_hash": content_hash,
                    "embedding": embedding_value,
                    "updated_at": now,
                },
                synchronize_session=False,
            )

    def upsert_meal_embedding(
        self,
        user_id: str,
        meal_entry_id: str,
        embedding_model: str,
        content_hash: str,
        embedding_value: str,
    ) -> None:
        now = utc_now()
        filters = [
            MealEmbeddingORM.user_id == user_id,
            MealEmbeddingORM.meal_entry_id == meal_entry_id,
            MealEmbeddingORM.embedding_model == embedding_model,
        ]
        try:
            with self._session_scope() as session:
                existing = session.query(MealEmbeddingORM).filter(*filters).one_or_none()
                if existing:
                    existing.content_hash = content_hash
                    existing.embedding = embedding_value
                    existing.updated_at = now
                    session.add(existing)
                    return

                session.add(
                    MealEmbeddingORM(
                        id=str(uuid4()),
                        user_id=user_id,
                        meal_entry_id=meal_entry_id,
                        embedding_model=embedding_model,
                        content_hash=content_hash,
                        embedding=embedding_value,
                        created_at=now,
                        updated_at=now,
                    )
                )
        except IntegrityError:
            self._update_embedding_row(
                MealEmbeddingORM, filters, content_hash, embedding_value, now
            )

    # -----------------------------------------------------------------------
    # Vinyl embeddings
    # -----------------------------------------------------------------------

    def upsert_vinyl_embedding(
        self,
        user_id: str,
        vinyl_record_id: str,
        embedding_model: str,
        content_hash: str,
        embedding_value: str,
    ) -> None:
        now = utc_now()
        filters = [
            VinylEmbeddingORM.user_id == user_id,
            VinylEmbeddingORM.vinyl_record_id == vinyl_record_id,
            VinylEmbeddingORM.embedding_model == embedding_model,
        ]
        try:
            with self._session_scope() as session:
                existing = session.query(VinylEmbeddingORM).filter(*filters).one_or_none()
                if existing:
                    existing.content_hash = content_hash
                    existing.embedding = embedding_value
                    existing.updated_at = now
                    session.add(existing)
                    return

                session.add(
                    VinylEmbeddingORM(
                        id=str(uuid4()),
                        user_id=user_id,
                        vinyl_record_id=vinyl_record_id,
                        embedding_model=embedding_model,
                        content_hash=content_hash,
                        embedding=embedding_value,
                        created_at=now,
                        updated_at=now,
                    )
                )
        except IntegrityError:
            self._update_embedding_row(
                VinylEmbeddingORM, filters, content_hash, embedding_value, now
            )
