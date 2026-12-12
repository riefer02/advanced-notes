# Product Analytics

Self-hosted, privacy-friendly analytics. No third-party provider, no IP address, user agent, referrer, session fingerprint, or free-text user content.

## Storage

`analytics_events`:

| Column | Notes |
| --- | --- |
| `id` | UUID |
| `user_id` | Clerk user id |
| `name` | lowercase snake_case/dot-separated, ≤64 chars |
| `properties_json` | small JSON bag (IDs, enums, booleans, counts), ≤2KB / 20 keys |
| `created_at` | server timestamp |

Indexed by `(user_id, created_at)` and `(name, created_at)`.

## Ingestion

`POST /api/analytics/events` (authenticated):

```json
{ "events": [{ "name": "search_opened", "properties": { "kind": "note" } }] }
```

1–50 events per batch; returns `202 {"accepted": N}`. Validation rejects non-object properties, oversized payloads, and invalid names.

## Frontend

`frontend/src/lib/analytics.ts` batches events in memory (2s debounce, 20 per request) and never throws into the UI. Offline events are dropped rather than replayed later.

Instrumented events:

- `dashboard_viewed`
- `search_opened`, `search_result_opened` (`kind`)
- `ask_submitted` (`status`), `question_answered` (only with ≥1 cited source), `ask_no_results`, `citation_opened` (`kind`)
- `note_created` (`source`: `typed` | `audio` | `offline` | `offline_audio`)
- `meal_logged` (`source`: `voice` | `manual`)
- `vinyl_added`
- `summary_generated` (`status`) — legacy Summaries surface
- `review_generated` (`status`, `period`: `week` | `month`)
- `feedback_submitted` (`type`, `rating_present`)
- `data_export_started` (`format`)
- `account_deletion_started`

Do not add note/meal text, names, emails, or other PII to properties.

## Admin summary

`GET /api/admin/analytics/summary?days=30` (admin only) returns aggregates plus
the product loop metrics. No per-user or property drill-down is returned.

- **Activation** — of users whose first-ever event falls in the window *and*
  whose 7-day window has fully elapsed (mature), the share who create a note
  and get an answer within 7 days. Fresh signups are excluded so the rate is
  not biased downward while they still have time to activate. There is no
  separate signup event; a user's first analytics event is the signup proxy.
- **North star** — answered questions per active user over the last 7 days.
  Successful `ask_submitted` events count for legacy data; `question_answered`
  is the clean signal. The per-user max prevents double counting when both fire.
- **Breadth** — share of active users who touched 2+ of notes, meals, and vinyl
  in the window. This is the "is breadth a moat?" test.
- **Cohorts** — weekly new-user cohorts with W1–W4 retention. A rate is `null`
  when that offset window has not fully elapsed yet.
- **Trust** — citation opens per answered question. A successful answer with no
  source open is not evidence that the analysis layer was trusted.

Aggregation happens in Python over a compact `(user_id, name, properties, created_at)`
read so SQLite and PostgreSQL agree; revisit if event volume grows.

## Retention

The email worker's daily maintenance deletes `analytics_events` older than
365 days — the widest window the admin summary can query. It runs only in the
background worker, never on a request path.

## Privacy

- Events are user-scoped and purged by account deletion.
- No IP/user-agent capture.
- The table is not a shadow copy of content; keep properties to IDs/enums/counts.

## Follow-ups

- A frontend unit test for batching.
- The final <2s batch can be lost on tab close (`sendBeacon` cannot set auth headers); acceptable for product metrics.
