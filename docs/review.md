# Review

A review is a cited reflection over a time window. It is the same retrieval
problem as Ask with a different output contract: a period, a comparison with the
previous period, and every claim tied to a source.

## What the user sees

- **Today** — capture and the next review.
- **Review** — the history of weekly and monthly reviews.
- **Ask** — an on-demand question with the same citation rules.

A review answers four questions:

1. What actually happened in this period?
2. Which themes recur?
3. What changed compared with the previous period?
4. What is still open, and what is worth considering?

The last section is optional and phrased as possibilities. A thin period says so
instead of inventing a pattern.

## API

`POST /api/reviews`

```json
{
  "period": "week",
  "end_date": "2026-12-12"
}
```

- `period` is `week` (7 days) or `month` (30 days).
- `end_date` is an ISO date and defaults to today in UTC.
- The window is inclusive. The previous window is the same length immediately
  before it.

The response is a `ReviewResult` plus metadata:

```json
{
  "headline": "A steady week.",
  "summary": "You wrote about a run [[note:…]].",
  "themes": ["movement"],
  "changes": ["More walks than last week"],
  "open_loops": ["Call the dentist"],
  "suggestions": ["Keep the streak"],
  "cited_source_ids": ["note:…"],
  "digest_id": "…",
  "period": "week",
  "start": "2026-12-06",
  "end": "2026-12-12",
  "sources": [
    {
      "source_id": "note:…",
      "kind": "note",
      "title": "Morning run",
      "date": null,
      "updated_at": "2026-12-10T12:00:00"
    }
  ]
}
```

An empty period returns a short message, `digest_id: null`, no sources, and does
not call the model.

## Storage

Reviews are stored in the existing `digests` table as JSON so the history is one
list and no migration is required:

```json
{
  "kind": "review",
  "period": "week",
  "start": "2026-12-06",
  "end": "2026-12-12",
  "review": { "...": "the ReviewResult" },
  "sources": [{ "source_id": "note:…", "kind": "note", "title": "…" }]
}
```

The stored source list deliberately excludes `content_excerpt`: the note body is
already in `notes`, and a review should not become a second copy of it.

## Retrieval

`ReviewRunner` retrieves:

- notes created in the window,
- meals whose `meal_date` is in the window,
- records added in the window.

Ask uses the same source contract but adds semantic search over notes, meals,
and records. Reviews do not use semantic search: a review should see what was
captured, not only what matches a question.

## Citation integrity

`sanitize_review` removes any citation that does not point at a retrieved source,
including previous-period IDs. The cited list is then rebuilt from the inline
markers that survive. The UI renders `[[note:…]]`, `[[meal:…]]`, and
`[[vinyl:…]]` as clickable chips.

## Evaluation

`scripts/eval_reviews.py` seeds an empty week, a rich week, a thin week, and a
week with a previous period. It checks citation validity, unknown IDs, list
caps, and the empty path. The empty case is offline; the live cases call OpenAI
and cost a few cents.

```bash
cd backend
.venv/bin/python ../scripts/eval_reviews.py --trials 1
```

This is a regression check for prompt/model changes, not a benchmark.
