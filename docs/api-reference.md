# REST API Reference

Complete API documentation for the Chisos backend.

**Base URL:** `http://localhost:5001/api`

---

## Transcription

### POST `/transcribe`

Transcribe audio and automatically categorize/save to database.

This endpoint requires audio clips to be enabled (`AUDIO_CLIPS_ENABLED=true`) because the backend persists the original audio in object storage.

**Request:**
- **Content-Type:** `multipart/form-data` or `application/octet-stream`
- **Body:** Audio file (WAV, FLAC, OGG, WebM, MP3) or raw audio bytes

**Response:** `200 OK`
```json
{
  "text": "Transcribed text content",
  "meta": {
    "device": "openai-api",
    "model": "gpt-transcribe",
    "language": "en",
    "duration": 3.48
  },
  "audio": {
    "clip_id": "uuid",
    "storage_key": "dev/user_123/uuid.webm"
  },
  "categorization": {
    "note_id": "uuid",
    "action": "create_subfolder",
    "title": "React Performance Optimization",
    "summary": "Notes on improving React performance with useMemo and useCallback.",
    "folder_path": "blog-ideas/react",
    "filename": "optimize-performance-2025-11-08.md",
    "tags": ["react", "performance", "blog"],
    "confidence": 0.92,
    "reasoning": "Content discusses blog post idea about React optimization"
  }
}
```

**Errors:**
- `400`: No audio data provided
- `501`: Audio clips are disabled (enable with `AUDIO_CLIPS_ENABLED=true`)
- `500`: Transcription/categorization error

---

## Audio clips

Audio bytes are stored in object storage (S3/S3-compatible). The database stores clip metadata scoped to the authenticated user.

All endpoints in this section return `501` if audio clips are disabled.

### POST `/audio-clips`

Create a pending audio clip row and return a presigned PUT URL for direct upload.

**Request:** `application/json`
```json
{ "note_id": "optional-note-id", "mime_type": "audio/m4a", "bytes": 1234, "duration_ms": 1000 }
```

**Response:** `200 OK`
```json
{
  "clip": { "id": "uuid", "note_id": "uuid", "mime_type": "audio/m4a", "bytes": 1234, "status": "pending" },
  "upload": { "url": "https://...", "method": "PUT", "headers": { "Content-Type": "audio/m4a" }, "storage_key": "dev/user/uuid.m4a", "expires_at": "..." }
}
```

### POST `/audio-clips/<clip_id>/complete`

Mark a pending clip as ready after the client uploads to object storage.

The backend verifies the upload exists (HEAD) and validates `bytes` and `mime_type` before marking `ready`.

### GET `/audio-clips/<clip_id>/playback`

Return a presigned GET URL for playback.

### DELETE `/audio-clips/<clip_id>`

Delete clip metadata and best-effort delete the stored object.

### GET `/notes/<note_id>/audio`

Convenience endpoint: return the note’s primary (most recent ready) audio clip + playback URL.

---

## Notes

### POST `/notes`

Create a **manual (typed) note** without audio or AI categorization.

**Request Body:**
```json
{
  "title": "Optional title (defaults to the first line)",
  "content": "The note body. Required and must not be blank.",
  "summary": "Optional short summary",
  "folder_path": "inbox",
  "tags": ["ideas", "product"]
}
```

Validation:
- `content` is required (max 200,000 characters).
- `title` defaults to the first non-empty line, max 500 characters.
- `folder_path` defaults to `inbox`; empty path segments are collapsed.
- Tags are lowercased, de-duplicated, and capped at 20.

**Response:** `201 Created` with the created note. `model_version` is `manual`
and `confidence` is `1.0`, which distinguishes human-authored notes from
transcribed ones. A best-effort embedding refresh runs after the save, so the
note is also reachable from semantic search.

### GET `/notes`

List notes with optional filtering.

**Query Parameters:**
- `folder` (optional): Filter by folder path (e.g., `blog-ideas/react`)
- `view` (optional, default: `active`): `active`, `archived`, or `trash`
- `limit` (optional, default: 50): Maximum results
- `offset` (optional, default: 0): Pagination offset

`total` is the true number of matching notes for the user, not the page size.
Archived and trashed notes are excluded from `active`, search, tags, folders,
and dashboard counts.

**Response:** `200 OK`
```json
{
  "notes": [
    {
      "id": "uuid",
      "title": "React Performance Tips",
      "summary": "Notes on optimizing React with useMemo and useCallback.",
      "content": "# React Performance Optimization\n...",
      "folder_path": "blog-ideas/react",
      "filename": "optimize-performance-2025-11-08.md",
      "tags": ["react", "performance", "optimization"],
      "confidence": 0.92,
      "transcription_duration": 3.48,
      "model_version": "gpt-transcribe",
      "word_count": 125,
      "created_at": "2025-11-08T10:30:00Z",
      "updated_at": "2025-11-08T10:30:00Z"
    }
  ],
  "total": 1,
  "limit": 50,
  "offset": 0,
  "view": "active"
}
```

### GET `/notes/<note_id>`

Get a specific note by ID.

**Response:** `200 OK`
```json
{
  "id": "uuid",
  "title": "React Performance Tips",
  "summary": "Notes on optimizing React with useMemo and useCallback.",
  "content": "# React Performance Optimization\n...",
  "folder_path": "blog-ideas/react",
  "filename": "optimize-performance-2025-11-08.md",
  "tags": ["react", "performance", "optimization"],
  "confidence": 0.92,
  "transcription_duration": 3.48,
  "model_version": "gpt-transcribe",
  "word_count": 125,
  "source": "audio",
  "language": null,
  "version": 2,
  "pinned_at": null,
  "archived_at": null,
  "deleted_at": null,
  "created_at": "2025-11-08T10:30:00Z",
  "updated_at": "2025-11-08T10:30:00Z"
}
```

**Errors:**
- `404`: Note not found

### PUT `/notes/<note_id>`

Update an existing note.

**Request:** `application/json`
```json
{
  "content": "Updated content (optional)",
  "title": "New Title (optional)",
  "summary": "New summary (optional)",
  "folder_path": "new/folder (optional)",
  "tags": ["tag1", "tag2"] (optional)
}
```

**Response:** `200 OK`
```json
{
  // Updated note object
}
```

**Errors:**
- `400`: No data provided
- `404`: Note not found
- `409`: Note is in Trash (restore it before editing)
- `500`: Update failed

Every successful update snapshots the previous state into `note_revisions` and
increments `version`.

### DELETE `/notes/<note_id>`

Move a note to **Trash**. Audio, embeddings, revisions, and the note row are
kept so it can be restored.

**Response:** `200 OK`
```json
{
  "success": true,
  "message": "Note {note_id} moved to trash",
  "deleted": true
}
```

**Errors:**
- `404`: Note not found

### POST `/notes/<note_id>/restore`

Restore a trashed note to the active list.

**Response:** `200 OK` with the restored note.

### DELETE `/notes/<note_id>/permanent`

Permanently delete a **trashed** note: its row, revisions, embeddings, and
(best-effort) audio objects.

**Response:** `200 OK`
```json
{ "success": true, "message": "Note {note_id} permanently deleted" }
```

**Errors:**
- `404`: Note not found
- `409`: Note is not in Trash

### POST `/notes/<note_id>/pin`

Body: `{"pinned": true}` or `{"pinned": false}`. Pinned notes sort first in the
Active list. Returns the updated note.

### POST `/notes/<note_id>/archive`

Body: `{"archived": true}` or `{"archived": false}`. Archived notes disappear
from Active, search, tags, folders, and dashboard counts. Returns the updated
note.

### GET `/notes/<note_id>/revisions`

List saved snapshots, newest first.

```json
{
  "revisions": [
    {
      "id": "uuid",
      "note_id": "uuid",
      "version": 2,
      "title": "Previous title",
      "summary": null,
      "content": "Previous content",
      "folder_path": "inbox",
      "tags": ["ideas"],
      "word_count": 42,
      "edit_source": "user",
      "created_at": "2026-11-10T12:00:00Z"
    }
  ],
  "current_version": 3,
  "limit": 50,
  "offset": 0
}
```

### POST `/notes/<note_id>/revisions/<version>/restore`

Replace the note with a saved snapshot. The current state is snapshotted first,
so a restore is itself undoable. Returns the updated note.

### GET `/notes/<note_id>/transcripts`

List raw ASR transcripts stored for a note. Transcripts are separate from the
note body; the note's legacy metadata columns remain for compatibility.

```json
{
  "transcripts": [
    {
      "id": "uuid",
      "note_id": "uuid",
      "audio_clip_id": "uuid",
      "text": "raw transcript",
      "language": "en",
      "model": "gpt-transcribe",
      "duration_seconds": 12.4,
      "confidence": 0.92,
      "created_at": "2026-11-10T12:00:00Z"
    }
  ]
}
```

---

## Folders

### POST `/folders/<path>/rename`

Rename a folder and its entire subtree. `folder_path` stays in sync for
backward compatibility; `folders` is the rename-capable entity.

**Request Body:**
```json
{ "new_path": "projects" }
```

**Response:** `200 OK`
```json
{
  "success": true,
  "old_path": "work",
  "new_path": "projects",
  "renamed_notes": 2
}
```

**Errors:** `400` cannot move into itself, `404` folder not found,
`409` target already exists.

### GET `/folders`

Get the complete folder hierarchy tree.

**Response:** `200 OK`
```json
{
  "folders": {
    "name": "",
    "path": "",
    "note_count": 0,
    "subfolders": [
      {
        "name": "blog-ideas",
        "path": "blog-ideas",
        "note_count": 0,
        "subfolders": [
          {
            "name": "react",
            "path": "blog-ideas/react",
            "note_count": 2,
            "subfolders": []
          }
        ]
      },
      {
        "name": "grocery",
        "path": "grocery",
        "note_count": 1,
        "subfolders": []
      }
    ]
  }
}
```

### GET `/folders/<path:folder_path>/stats`

Get statistics for a specific folder.

**Response:** `200 OK`
```json
{
  "note_count": 2,
  "total_duration": 6.5,
  "avg_confidence": 0.91,
  "top_tags": ["react", "performance", "optimization"]
}
```

---

## Tags

### GET `/tags`

Get all unique tags across all notes.

**Response:** `200 OK`
```json
{
  "tags": [
    "react",
    "performance",
    "optimization",
    "blog",
    "grocery",
    "meeting"
  ]
}
```

### GET `/tags/<tag>/notes`

Get all notes with a specific tag.

**Response:** `200 OK`
```json
{
  "tag": "react",
  "notes": [
    {
      // Note object
    }
  ]
}
```

---

## Search

### GET `/search`

Full-text search across all notes (uses SQLite FTS5).

**Query Parameters:**
- `q` (required): Search query

**Response:** `200 OK`
```json
{
  "query": "React optimization",
  "results": [
    {
      "id": "uuid",
      "title": "React Performance Tips",
      "summary": "Notes on optimizing React with useMemo and useCallback.",
      "content": "# React Performance Optimization\n...",
      "folder_path": "blog-ideas/react",
      "snippet": "# <mark>React</mark> Performance <mark>Optimization</mark>\n...",
      "rank": 1.24,
      "tags": ["react", "performance", "optimization"],
      "created_at": "2025-11-08T10:30:00Z"
    }
  ]
}
```

**Errors:**
- `400`: Query parameter 'q' is required

---

## Library

### GET `/library`

One feed for the unified Library page: notes, meals, vinyl records, and non-suggested tasks, newest first.

**Query params**
- `limit` — 1–100 (default 25).
- `type` — optional `note`, `meal`, `vinyl`, or `todo`.

**Response**
```json
{
  "items": [{ "kind": "note", "id": "…", "timestamp": "…", "data": { } }],
  "counts": { "note": 25, "meal": 12, "vinyl": 3, "todo": 8 },
  "limit": 25,
  "has_more": true
}
```

The server currently issues one indexed query per domain and merges in memory. Cursor pagination / SQL UNION is a scale follow-up.

---

## Meals

### POST `/meals`

Create a typed meal without audio or AI extraction. Optional `?calendar_owner=` for a shared calendar with edit permission.

```json
{
  "meal_type": "dinner",
  "meal_date": "2026-02-03",
  "meal_time": "19:30",
  "transcription": "optional note",
  "items": [{ "name": "Pasta", "portion": "1 bowl" }]
}
```

At least one item or note is required. Returns the saved meal (201).

### POST `/meals/extract-photo`

Preview a meal from a photo. Multipart `file`; JPEG/PNG/WebP/HEIC, max 6MB. Requires the `ai_calls` quota. Nothing is saved.

Returns `{meal_type, meal_date, meal_time, items, confidence, reasoning}` for review; save with `POST /meals`.

### GET `/meals/search?q=…&limit=20`

Search the signed-in user's meals by transcript or food-item name. `q` must be at least 2 characters; `limit` is 1–50.

**Response**: `{ "query": "…", "meals": [ … ] }`.

### POST `/meals/transcribe?meal_date=YYYY-MM-DD`

Transcribe audio and extract a meal. An explicit `meal_date` wins over dates inferred from the transcript. Requires `AUDIO_CLIPS_ENABLED` and the `transcription` quota.

---

## Ask Notes (AI)

### POST `/ask`

Ask a natural-language question about your notes. The backend uses AI to create a structured query plan (time range/tags/folders), then performs hybrid retrieval (filters + full-text search + embeddings) before generating a markdown answer with sources.

**Request:** `application/json`

```json
{
  "query": "Tell me what I've been eating in February",
  "max_results": 12,
  "debug": false
}
```

**Response:** `200 OK`

```json
{
  "answer_markdown": "…markdown answer…",
  "query_plan": {
    "intent": "summary",
    "time_range": { "start_date": "2025-02-01", "end_date": "2025-02-28", "timezone": null, "is_confident": true },
    "include_tags": ["food"],
    "exclude_tags": [],
    "folder_paths": null,
    "keywords": ["eating", "food"],
    "semantic_query": "what did I eat in February",
    "result_limit": 12
  },
  "sources": [
    { "note_id": "uuid", "title": "Food log", "updated_at": "2025-12-12T23:22:14.716526", "tags": ["food"], "snippet": "…", "score": 0.83 }
  ],
  "warnings": [],
  "followups": ["What did I eat most often?", "Show a timeline of meals in February"]
}
```

**Errors:**
- `400`: Body field `query` is required
- `401`: Missing/invalid authentication token
- `500`: Server-side error (often model access/quota or provider errors)

---

## Reviews (AI)

### POST `/reviews`

Generate a cited reflection over a 7-day or 30-day window. The review uses the
same source contract as Ask, compares against the previous window, and stores
the result in the digest history.

**Request:** `application/json`

```json
{
  "period": "week",
  "end_date": "2026-12-12"
}
```

`period` is `week` or `month`; `end_date` defaults to today in UTC.

**Response:** `200 OK`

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
    { "source_id": "note:…", "kind": "note", "title": "Morning run" }
  ]
}
```

An empty window returns a short message, `digest_id: null`, and no sources; it
does not call the model. See [Review](./review.md) for the stored shape, citation
sanitization, and the eval script.

**Errors:**
- `400`: Invalid `period` or `end_date`
- `401`: Missing/invalid authentication token
- `503`: Model provider unavailable

---

## Administration

`GET /admin/ops/summary` includes `mcp_audit` with the count of pending revocation
events and the age in seconds of the oldest pending event. The field is `null`
when the database is unavailable. This snapshot describes service health. The
account-scoped activity endpoint supplies personal history.

All `/admin/*` endpoints require a Clerk user id listed in `ADMIN_USER_IDS`.
Email addresses are not an authorization boundary. Non-admins receive `403`.

### GET `/admin/ops/summary`

One-screen operational snapshot: database health, 1h/24h error counts, top
error fingerprints, email-outbox state, worker heartbeat age, open problem
reports, and whether admin email is configured.

### GET `/admin/reports`

List persisted problem reports. Query: `status` (`new|triaged|resolved|ignored`),
`limit`, `offset`.

### POST `/admin/reports/<report_id>/status`

Body `{"status": "triaged"}`. Moves a report through triage.

### GET `/admin/ops/events`

Recent server-error and degraded-dependency events. `GET /admin/ops/events/<id>`
returns one event including the traceback.

### POST `/admin/test-alert`

Queues a test email through the same outbox/SES path. Returns
`{"queued": bool, "email_configured": bool, "recipients": int}`.

### GET `/admin/analytics/summary`

Admin-only aggregate analytics for the last `days=1..365` (default 30): totals, distinct users, counts by event name, daily counts, activation, the north-star ratio, domain breadth, and weekly retention cohorts. No per-user or property drill-down.

**Response**: `{generated_at, days, since, total_events, unique_users, by_name: [{name, count}], daily: [{date, count}], activation: {window_days, new_users, mature_users, activated_users, rate}, north_star: {window_days, answered_questions, active_users, per_active_user}, breadth: {active_users, multi_domain_users, rate}, cohorts: [{week_start, cohort_size, w1, w2, w3, w4}]}`. A cohort rate is `null` when that week offset has not fully elapsed.

### POST `/admin/outbox/retry`

Requeues failed emails and reclaims rows stranded in `sending` by a crashed
worker. Body is optional: `{"limit": 100, "include_stuck": true}`. Returns
`{"requeued": int, "reclaimed": int}`.

---

## Product analytics

### POST `/analytics/events`

Batch product events for the signed-in user. Events are stored without IP, user agent, referrer, or free-text content.

```json
{ "events": [{ "name": "search_opened", "properties": { "kind": "note" } }] }
```

1–50 events; names are lowercase snake_case or dot-separated (≤64 chars); properties are JSON objects ≤2KB / 20 keys. Returns `202 {"accepted": N}`.

## MCP pilot credentials and audit history

These `/api` routes support the MCP gateway on deployments with the pilot
enabled. Use a Clerk session JWT for token management and account history.
Present the personal token as a bearer credential to the gateway's `/mcp` URL.
[Gateway setup](./railway-deployment.md#mcp-gateway-staging)

### GET `/integrations/tokens`

Returns `resource`, `can_create`, and the signed-in account's `tokens`. Token
metadata includes the label, hint, scopes, expiration, revocation, and last-use
timestamps. The response uses `Cache-Control: no-store`.

### POST `/integrations/tokens`

Create a token for an enrolled account with a recently verified Clerk session.
Send a printable `label` of 1–80 characters, `scopes`, and `expires_in_days`.
The expiry defaults to 30 days and accepts 7, 30, or 90. An account may have up
to 10 active tokens. This endpoint returns `201` with `token` metadata and the
`secret` once. Store the secret in your client's credential store.

| Scope | Note actions |
| --- | --- |
| `notes:read` | List and read |
| `notes:create` | Create |
| `notes:update` | Edit |
| `notes:delete` | Move to Trash and restore |

### DELETE `/integrations/tokens/{token_id}`

Revoke one owned token. `DELETE /integrations/tokens` revokes all tokens for the
signed-in account. Successful revocation returns `204`.

### GET `/integrations/audit`

List recent MCP activity for the signed-in account. Authenticate with a Clerk
session JWT. History includes token issuance and revocation, note changes,
unchanged writes, and successful retries that returned an existing receipt.

- `limit` defaults to 50 and accepts 1–100.
- `cursor` accepts `next_cursor` from the previous page. An invalid, expired,
  or inaccessible cursor returns `400`. Start at the first page to refresh.
- The response contains `events` and a nullable `next_cursor`. Each event contains
  `id`, `occurred_at` (UTC), `action`, `outcome`, `credential_type`, `credential_id`,
  `note_id`, `request_id`, and nullable `original_event_id`. Credential events identify the affected token.
  Gateway writes identify the acting PAT or OAuth client and include the gateway
  request ID. Replays link to the original event when the receipt has an audit ID.
  The `delete` action moves a note to Trash.
- Results are newest first with a 30-day window and `Cache-Control: no-store`.
  Account deletion erases the history.
- Revocation takes effect as soon as it commits. The worker fills in a pending
  revocation event if the audit insert temporarily fails. The event keeps the
  original revocation time.

Settings displays pages of 25 events. It refreshes activity after token issuance
and revocation. Use **Refresh activity** to see writes from a client or **Older
activity** to page through the retained history. An event can link to its note
and, when visible on the same page, the original event for a replay.

## Data export

### GET `/export`

Download everything the signed-in user owns in one request.

**Query params**
- `format` — `zip` (default) or `json`.

The JSON payload includes profile, settings, folders, tags, notes (active, archived, and trashed), todos, meals, vinyl, digests, Ask history, and audio-clip metadata. The ZIP adds `data.json`, `README.txt`, one Markdown file per note under `notes/`, and `audio/*` for ready clips when audio clips are enabled. Clips that are not ready or missing from storage are counted in the README. PDF is not included.

**Response**: a `application/json` or `application/zip` attachment named `chisos-export-YYYY-MM-DD.*`.

### DELETE `/account`

Permanently delete the signed-in account's app data.

**Body**
```json
{ "confirm": "DELETE" }
```

Deletes notes, revisions, transcripts, audio metadata, embeddings, todos, meals, vinyl records/images/tracks, folders, tags, digests, Ask history, analytics events, feedback/problem reports, usage counters, friendships, shares, profile, and settings. S3 objects are deleted first; if that fails the request returns `503` and the database purge is not attempted. When `CLERK_SECRET_KEY` is configured, the Clerk user is deleted best-effort after the purge.

**Response**: `{"deleted": true, "clerk_deleted": true|false, "purged": {…}, "storage_objects": N}`.

## Utility

### GET `/health`

Cheap liveness check.

**Response:** `200 OK`
```json
{
  "status": "ok"
}
```

### GET `/health/ready`

Readiness check for an external uptime monitor. Verifies the database, the
email outbox backlog, and (in production-like environments) the email worker
heartbeat.

**Response:** `200 OK` when healthy, `503 Service Unavailable` when degraded.
```json
{
  "status": "ok",
  "environment": "production",
  "release": "abc1234",
  "components": {
    "database": { "status": "ok" },
    "outbox": { "status": "ok", "oldest_pending_age_seconds": null, "counts": {} },
    "worker": { "status": "ok", "heartbeat_age_seconds": 4 }
  }
}
```

### GET `/health/mcp`

Readiness check for the hosted MCP pilot, intended for an external uptime
monitor. It reports the private embedding worker heartbeat, the embedding
queue depth and age, and the pending revocation-audit backlog. Counts and ages
only; no note text, credentials, or user identifiers. Returns `enabled: false`
and `200` when the deployment does not configure `MCP_RESOURCE_URL`.

**Response:** `200 OK` when healthy, `503 Service Unavailable` when degraded.
```json
{
  "status": "ok",
  "enabled": true,
  "environment": "production",
  "release": "abc1234",
  "components": {
    "embedding_worker": {
      "status": "ok",
      "heartbeat_age_seconds": 12,
      "stale_after_seconds": 180
    },
    "embedding_backlog": {
      "status": "ok",
      "pending": 0,
      "exhausted": 0,
      "oldest_pending_at": null,
      "oldest_pending_age_seconds": null,
      "stale_after_seconds": 300
    },
    "revocations": {
      "status": "ok",
      "pending": 0,
      "oldest_pending_age_seconds": null,
      "max_pending": 50,
      "stale_after_seconds": 900
    }
  }
}
```

---

## Error Responses

All endpoints follow a consistent error format:

```json
{
  "error": "Error message describing what went wrong"
}
```

Common HTTP status codes:
- `400`: Bad Request (missing parameters, invalid input)
- `404`: Not Found (resource doesn't exist)
- `500`: Internal Server Error (server-side error)

---

## Testing

Use the provided test script:

```bash
cd backend
./test_api.sh
```

Or test individual endpoints with `curl`:

```bash
# Health check
curl http://localhost:5001/api/health

# List notes
curl http://localhost:5001/api/notes

# Search
curl "http://localhost:5001/api/search?q=react"

# Get folders
curl http://localhost:5001/api/folders
```

