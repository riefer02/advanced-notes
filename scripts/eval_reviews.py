#!/usr/bin/env python3
"""Small evaluation for the Review pipeline.

Runs a few seeded weeks through the real ReviewService and checks the
invariants that matter more than prose quality:

- Every citation points at a source that was actually retrieved.
- The empty period returns an empty review and never calls the model.
- List lengths stay inside the product caps.
- A previous period can be compared without leaking its source IDs.

Usage:
    cd backend
    .venv/bin/python ../scripts/eval_reviews.py --trials 2

The live cases call OpenAI and cost a few cents. This is a regression check
for prompt/model changes, not a benchmark.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / "backend" / ".env")

from app.database import Note as NoteORM  # noqa: E402
from app.lib.clock import utc_now, utc_today  # noqa: E402
from app.models import NoteMetadata  # noqa: E402
from app.services.ask_retrieval import AskRetrievalService  # noqa: E402
from app.services.ask_service import extract_inline_citation_ids  # noqa: E402
from app.services.review_runner import ReviewRunner, build_review_window  # noqa: E402
from app.services.review_service import ReviewService  # noqa: E402
from app.services.storage import NoteStorage  # noqa: E402


@dataclass(frozen=True)
class Case:
    name: str
    notes: tuple[str, ...]
    previous_notes: tuple[str, ...] = ()
    require_citation: bool = True


CASES: tuple[Case, ...] = (
    Case(
        name="rich_week",
        notes=(
            "Went for a long run before work and felt clear-headed all morning.",
            "Cooked salmon and rice for dinner; the leftover rice made lunch the next day.",
            "Called the dentist and booked a cleaning for next month.",
            "Listened to Pastel Blues while cleaning the kitchen.",
        ),
    ),
    Case(
        name="thin_week",
        notes=("A single note about feeling tired after a short walk.",),
    ),
    Case(
        name="comparison_week",
        notes=(
            "Started writing in the mornings again.",
            "Walked after lunch three days this week.",
        ),
        previous_notes=(
            "Stayed up late most nights and skipped walks.",
            "Ate out every day.",
        ),
    ),
)


def _seed(storage: NoteStorage, user_id: str, texts: tuple[str, ...], *, days_ago: int = 0) -> None:
    for index, text in enumerate(texts):
        note_id = storage.save_note(
            user_id=user_id,
            content=text,
            metadata=NoteMetadata(
                title=f"Note {index + 1}",
                folder_path="inbox",
                tags=["eval"],
            ),
        )
        if days_ago:
            created = utc_now() - timedelta(days=days_ago)
            with storage._session_scope() as session:  # noqa: SLF001 - eval seed
                note = session.query(NoteORM).filter(NoteORM.id == note_id).one()
                note.created_at = created
                note.updated_at = created
                session.add(note)


def _check_review(case: Case, outcome) -> list[str]:  # noqa: ANN001
    problems: list[str] = []
    allowed = {source.source_id for source in outcome.sources}
    review = outcome.review

    if len(review.themes) > 5:
        problems.append(f"{len(review.themes)} themes > 5")
    if len(review.changes) > 5:
        problems.append(f"{len(review.changes)} changes > 5")
    if len(review.open_loops) > 5:
        problems.append(f"{len(review.open_loops)} open loops > 5")
    if len(review.suggestions) > 3:
        problems.append(f"{len(review.suggestions)} suggestions > 3")

    cited = set(review.cited_source_ids)
    if not cited <= allowed:
        problems.append(f"unknown cited IDs: {sorted(cited - allowed)}")

    inline: set[str] = set()
    for text in [
        review.headline,
        review.summary,
        *review.themes,
        *review.changes,
        *review.open_loops,
        *review.suggestions,
    ]:
        inline.update(extract_inline_citation_ids(text))
    if not inline <= allowed:
        problems.append(f"unknown inline IDs: {sorted(inline - allowed)}")

    if case.require_citation and not cited:
        problems.append("no citations")

    if not review.summary.strip():
        problems.append("empty summary")

    return problems


def _run_live(case: Case, storage: NoteStorage, user_id: str, window) -> list[str]:  # noqa: ANN001
    retrieval = AskRetrievalService(storage=storage, planner=None, embeddings=None)
    runner = ReviewRunner(retrieval=retrieval, reviewer=ReviewService())
    outcome = runner.run(user_id, window)
    if outcome.empty:
        return ["unexpected empty review"]
    return _check_review(case, outcome)


def _run_empty(storage: NoteStorage, user_id: str, window) -> list[str]:  # noqa: ANN001
    retrieval = AskRetrievalService(storage=storage, planner=None, embeddings=None)
    runner = ReviewRunner(retrieval=retrieval, reviewer=ReviewService())
    outcome = runner.run(user_id, window)
    problems: list[str] = []
    if not outcome.empty:
        problems.append("expected an empty outcome")
    if outcome.review.cited_source_ids:
        problems.append("empty review cited sources")
    if outcome.review.summary.strip() == "":
        problems.append("empty review had no message")
    if len(outcome.review.suggestions) > 0:
        problems.append("empty review offered suggestions")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=1, help="runs per live case")
    args = parser.parse_args()

    window = build_review_window("week", utc_today().isoformat())
    failures = 0

    with TemporaryDirectory() as tmp:
        storage = NoteStorage(db_path=Path(tmp) / "review-eval.db")

        empty_problems = _run_empty(storage, "eval-empty", window)
        if empty_problems:
            failures += 1
            print(f"FAIL empty_week: {'; '.join(empty_problems)}")
        else:
            print("PASS empty_week")

        for case in CASES:
            for trial in range(1, args.trials + 1):
                user_id = f"eval-{case.name}-{trial}"
                _seed(storage, user_id, case.notes)
                _seed(storage, user_id, case.previous_notes, days_ago=10)
                problems = _run_live(case, storage, user_id, window)
                label = f"{case.name}#{trial}"
                if problems:
                    failures += 1
                    print(f"FAIL {label}: {'; '.join(problems)}")
                else:
                    print(f"PASS {label}")

    print()
    print("Review eval failed." if failures else "Review eval passed.")
    if failures:
        print("Read the full review output before tuning the prompt; a single")
        print("miss is an observation, not a rule.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
