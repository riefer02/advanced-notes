# Chisos Improvement Roadmap

**Last updated:** 2026-12-12
**Deploy status (2026-12-12):** production runs `905f36c` (PR #85). The review loop, cross-domain Ask, analytics, and the MCP worker heartbeat are live. The MCP gateway still runs the December 11 pilot wrapper; its per-subject edge limits wait on that artifact.
**Owner:** Andrew (administrator)
**Working agreement:** one shippable slice per PR, verified against the checklist at the bottom. Dates are estimates, not promises. Anything not marked **Done** is not done, no matter how small.

---

## Product thesis

Chisos should be the best place to **ask your life a question and see the evidence**. Capture is the habit; the moat is a longitudinal first-person memory across life domains (notes, todos, meals, records, friends) with answers that cite the exact source and let you reopen the moment. The product is the corpus, the citation/verification loop, and the trust that it is yours.

Three rules for every feature:

1. **Capture must never require a decision.** Folder, title, and tags are optional.
2. **Nothing the user wrote may be lost.** Revisions, soft delete, drafts, and durable reports come before new AI features.
3. **Trust is a feature.** If it breaks, the administrator hears about it before users do.

---

## Status at a glance

| Area | State | Honest read |
|---|---|---|
| Audio capture + transcription | ✅ Done | Bounded, retryable; offline notes queue now included |
| Photo meal capture | ✅ Done (2026-11-25) | Vision preview in Meals → Photo; review before save |
| Manual typed notes | ✅ Done (2026-11-10) | `POST /api/notes`, Write tab, drafts, upload, retry |
| Unified Library | ✅ Done (2026-11-25) | One timeline for notes, meals, vinyl, tasks; `/api/library` |
| Admin communication | ✅ Core done (2026-11-10) | Durable reports, ops events, readiness, daily digest, `/admin` |
| Migration reproducibility | ✅ Done (2026-11-10) | Clean SQLite up/down in CI |
| Production DB safety | ✅ Done (2026-11-10) | Refuses SQLite in production |
| Note history / undo | ✅ Done (2026-11-10) | Per-edit snapshots + restore; dirty guard + local drafts |
| Soft delete / archive / pin | ✅ Done (2026-11-10) | Trash, Archived, Pin; automatic retention purge still pending |
| Search at scale | ✅ Done (2026-11-10) | Postgres GIN, SQLite FTS, HNSW, unified `/api/library` feed |
| Tags/folders model | ✅ Done (2026-11-10) | Normalized tags/folders; tag results now paginate |
| Usage / quotas | ✅ Done (2026-11-25) | Settings usage card, 80% warning, humanized 429s |
| Review loop | ✅ Done (2026-12-12) | Weekly/monthly cited reflection with previous-period comparison; `/api/reviews`; Summaries folded into Review |
| Product analytics | ✅ Live (2026-12-12) | Events, activation, north star, breadth, cohorts, citation trust, and 365-day retention |
| Account export / deletion | 🟡 Partial (2026-11-30) | JSON + Markdown ZIP, audio when enabled, and full purge; PDF pending |
| Mobile / quick capture | 🟡 Partial (2026-11-25) | Installable PWA + offline notes; offline meals/vinyl, share target pending |
| Backups + restore drill | ✅ Hosted database verified (2026-12-07) | Encrypted daily archives and isolated restores. [Operator procedure](./incident-runbook.md#4-postgresql-backup-and-recovery) |
| External uptime + Sentry | 🟢 Uptime live; Sentry not configured | Checkly monitors API readiness + frontend; `SENTRY_DSN` is absent in production |
| MCP pilot | 🟢 Worker live (2026-12-12) | PAT-only gateway, private verifier, audit history, and `note-embedding-worker` heartbeat at 200; gateway artifact rollout pending |

---

## Phase plan

### Phase 0 — Reliability foundations · **Done 2026-11-10**
- [x] Clean `alembic upgrade head` and `downgrade base` on SQLite
- [x] CI step proving clean SQLite migrations
- [x] Refuse SQLite in `production`/`prod`/`staging` without `ALLOW_SQLITE=true`
- [x] Persist problem reports before notifying (`problem_reports`)
- [x] Bound OpenAI retries to fit the Gunicorn timeout; raise worker timeout; access logs
- [x] Advisory lock around migrations so replicas cannot race
- [x] 401 → Clerk sign-out instead of a stuck UI
- [x] Correct notes cache invalidation
- [x] Real note totals + folder counts

### Phase 1 — Manual capture · **Done 2026-11-10**
- [x] `POST /api/notes` (typed note, no audio/AI required)
- [x] Write tab with drafts, folder autocomplete, tags, `⌘/Ctrl+Enter`
- [x] Upload audio file (previously recording only)
- [x] Retain failed recording + retry/download
- [x] Open the created note automatically; `/notes?compose=1` and `?note=<id>`
- [x] Entry points: header, dashboard, command palette

### Phase 2 — Admin communication · **Core done 2026-11-10**
- [x] `ops_events` (queryable server-error + 503 record)
- [x] `service_heartbeats` + email-worker heartbeat
- [x] `GET /api/health/ready` (DB, outbox lag, worker heartbeat)
- [x] Admin auth by Clerk id (`ADMIN_USER_IDS`)
- [x] `/api/admin/ops/summary`, `/admin/reports`, `/admin/ops/events`, `/admin/test-alert`
- [x] Daily ops digest (only when something happened)
- [x] Dedupe error emails by route template, not raw path
- [x] Persist 503/degraded-dependency events without email storms
- [ ] **Sentry** (or equivalent) with release tagging — *built 2026-11-30; enable with `SENTRY_DSN` after deploy*
- [x] External uptime monitor hitting `/api/health/ready` — Checkly, 1-min, email alerts (2026-11-29)
- [ ] Secondary alert webhook (Slack/Discord) for P0 events — *Week 2*
- [ ] Bounce suppression list + admin-address bounce alert — *Week 2*
- [ ] Railway deploy-failure notifications enabled + documented — *Week 1*

### Phase 3 — Data safety · **Done 2026-11-10**
- [x] `notes.source` (`audio|manual|import`) and `notes.language`
- [x] `note_revisions` snapshot-on-update (title, content, summary, folder, tags, editor)
- [x] Restore a revision (`POST /api/notes/<id>/revisions/<version>/restore`)
- [x] History UI in `NoteDetail`
- [x] Soft delete (`deleted_at`) filtered from every read path; Trash view + restore
- [x] Archive + pin (`archived_at`, `pinned_at`) and Active/Archived/Trash filters
- [x] Permanent delete from Trash (audio + vectors + revisions) with confirmation
- [x] Tests: revision created on update, restore round-trip, soft-deleted note invisible everywhere, purge works
- [x] Autosave + unsaved-change guard in `NoteDetail` (2026-11-25)
- [ ] Automatic purge after a retention window (daily job)

**Exit criteria:** an accidental edit or delete is recoverable from the UI without database access. ✅

### Phase 4 — Search and schema correctness · **Core done 2026-11-25**
- [x] Postgres generated `search_vector` + GIN + `websearch_to_tsquery`
- [x] SQLite FTS query sanitization (no more 500 on quotes/operators)
- [x] Stop hardcoding `'english'` (`simple` default; per-language config is a follow-up)
- [x] Normalize tags (`tags`, `note_tags`) with backfill + dual-write
- [x] Folders as entities (`folders`, `notes.folder_id`) with subtree rename
- [x] `transcripts` table + raw ASR storage (legacy note columns retained)
- [x] Embeddings: model-level unique constraint, race-safe upsert, `content_hash` reuse, HNSW index
- [x] `usage_counters` with backfill and O(1) quota checks
- [x] Friendship unordered-pair uniqueness; `resource_shares.resource_id`
- [x] Fix `meal_embeddings` / `vinyl_embeddings` `text → vector` drift
- [ ] Remove duplicate indexes; add missing FKs (deferred: not user-facing; needs an index-by-index rollout)
- [x] Tests + migration up/down on SQLite **and** Postgres (pg18 + pgvector container)

**Exit criteria:** tag click and folder rename are index-backed; a 10k-note account searches in under 200 ms locally.

### Phase 5 — Capture and navigation UX · **Core done 2026-11-25**
- [ ] Quick-capture hotkey (`n` / `⌘⇧N`) from anywhere
- [ ] Mobile share target / email-in / file import
- [ ] Inbox + weekly triage (AI suggests, human confirms, undo)
- [x] Notes list: pagination or infinite scroll (2026-11-25)
- [ ] j/k navigation and multi-select bulk actions
- [x] SlideOver focus trap + restore + `aria-labelledby`
- [x] Replace `confirm()`/`alert()` with inline confirmation (2026-11-25)
- [ ] Toast-based undo for destructive actions
- [x] Offline banner from `navigator.onLine`; don't show infinite skeletons
- [x] Offline notes queue with per-user IndexedDB replay (2026-11-25)
- [ ] `vite:preloadError` reload for post-deploy tabs
- [x] Move note/query state into search params (`?note=&q=&compose=1`) (2026-11-25)
- [ ] Move tag/folder selection into search params
- [ ] Remove dead design-system components or adopt them; unify page shell
- [x] Dark mode supported end-to-end
- [x] Unified Library + primary-nav collapse (2026-11-25)

**Exit criteria:** a keyboard-only user can capture, find, edit, and file a note; a phone user can capture and open the result in one tap.

### Phase 6 — Trust, privacy, portability · **Core done 2026-11-25**
- [x] One-click Markdown + JSON export (2026-11-25; audio binaries added 2026-11-30 when clips are enabled)
- [ ] Audio retention controls (keep audio / transcript only / auto-purge N days)
- [ ] Consent-first recording UX (disclosure + spoken consent line + consent log)
- [x] Account deletion path that purges notes, audio, embeddings, shares, analytics (2026-11-25)
- [ ] Subprocessor + privacy page in docs
- [ ] Optional BYOK AI key per user
- [ ] Per-note "never send to AI" toggle

**Exit criteria:** a user can leave with all their data and know exactly what was stored.

### Phase 7 — Differentiators · **Weeks 5–6 (Dec 8–19)**
- [ ] Timestamped citations + audio deep links in Ask answers
- [x] Cross-domain Ask citing notes, meals, and records (semantic notes + meal/vinyl vectors; 2026-12-12)
- [ ] Hybrid retrieval (BM25 + vectors + RRF) with reranker
- [ ] Speaker-labeled transcripts (with realistic expectations) + action items → todos
- [x] Typed-object feed across notes/meals/vinyl/todos (`/api/library`, 2026-11-25)
- [x] Useful daily note / home surface (2026-11-25)
- [ ] Backlinks / auto-linked entities (people, records, meals)
- [ ] Prompt-injection defenses for ingested content (fencing, provenance tags)
- [x] Review eval for citation integrity, empty periods, and list caps (2026-12-12)
- [ ] Ask eval + faithfulness/context-precision tracking

**Exit criteria:** an answer can be verified in one click, and "what did I cook with chicken last month?" works across domains.

### Ongoing — Scale and operations
- [x] Daily encrypted PostgreSQL backups and a verified restore drill for the hosted instance (2026-12-07)
- [ ] Alert on stale backups and repeat recovery drills as the schema changes
- [ ] PgBouncer or smaller pools before a second replica; `statement_timeout`
- [ ] Generic `jobs` table; move embeddings/re-categorization off the request path
- [ ] Outbox crash safety: `claimed_at`, reclaim `sending` after 5 minutes, dead-letter UI
  - [x] `claimed_at`, automatic reclaim, and admin "Retry email outbox" (2026-11-10)
  - [ ] Dead-letter alert when `failed > 0`, plus an admin retry history
- [x] JWKS unknown-`kid` throttle + negative cache
- [x] `ProxyFix` / correct client IP behind Railway
- [ ] Structured JSON logging + request IDs on every response
- [ ] Retention/pruning for `token_usage`, `ask_history`, `ops_events`, `analytics_events`, sent emails
- [ ] S3 lifecycle rules + orphan sweeper
- [ ] Idempotency keys for user-facing POSTs
- [ ] Two replicas + zero-downtime deploy + single worker/leader lock

---

### Phase 8 — Product polish + capture expansion · **Done 2026-11-25**
- [x] Product design audit fixes (search, dirty edits, digest JSON, share context)
- [x] Unified Library timeline + Today/Library nav
- [x] Photo-based meal capture
- [x] Offline notes queue (typed + audio) with per-user replay
- [x] Settings usage/quota card and humanized 429s
- [x] Account JSON/Markdown ZIP export and full account purge
- [x] Self-hosted analytics ingestion + admin aggregate summary
- [x] Activation, north-star, breadth, retention cohorts, and citation-opened trust metric on `/admin` (2026-11-30)
- [x] Tag-result pagination and server-side meal search
- [x] Analytics retention (365d) in the daily worker (2026-11-30)
- [ ] Offline meals/vinyl + idempotency keys
- [ ] Library cursor pagination / SQL UNION at scale
- [ ] PDF in the account export

**Exit criteria:** the new surfaces are in production, but the next slice is offline breadth and analytics operations.

### Phase 9 — Review loop · **Done 2026-12-12**
- [x] `POST /api/reviews` with 7-day and 30-day windows
- [x] Previous-period comparison and "what changed"
- [x] Cited sources with clickable note, meal, and record chips
- [x] Summaries folded into Review; `/summaries` redirects to `/review`
- [x] Sidebar reduced to Today, Review, Library, Settings
- [x] Cross-domain semantic retrieval for meals and vinyl records
- [x] Review eval for citation integrity, empty periods, and output caps
- [ ] Add `https://api.chisos.xyz/api/health/mcp` to the external monitor
- [ ] Ask eval + answer faithfulness tracking

**Exit criteria:** a person can capture a week, read a cited review, open the evidence, and say what changed.

## Backlog by audit severity

### P0 (must never regress)
| Item | Status |
|---|---|
| Manual note creation | ✅ Done |
| Notifications durable when email is broken | ✅ Done |
| Production cannot silently use SQLite | ✅ Done |
| Clean migrations | ✅ Done |
| Request timeouts fit worker timeout | ✅ Done |
| Admin learns about errors via durable record + digest | ✅ Done |
| Note edits/deletes recoverable | ✅ Done (2026-11-10) |
| Out-of-band outage alerting (external monitor) | ✅ Checkly (2026-11-29) |
| Sentry-style exception capture | 🟡 Built (pending deploy); request IDs shipped |

### P1
| Item | Status |
|---|---|
| Note revisions / soft delete / archive / pin | ✅ Done (2026-11-10); auto-purge pending |
| Concurrent note edits | ✅ Optimistic version check → 409, no revision-collision 500 (2026-12-01) |
| Production guards fail closed | ✅ `Procfile` sets `APP_ENV`; PaaS markers imply production (2026-12-01) |
| Postgres FTS index + sanitized SQLite FTS | ✅ Done (2026-11-10) |
| Tags/folders normalized | ✅ Done (2026-11-10) |
| Embedding uniqueness + ANN + hash reuse | ✅ Done (2026-11-10) |
| Quota counters | ✅ Done (2026-11-10) |
| Outbox reclaim / dead letter | ✅ Reclaim + admin retry (2026-11-10); dead-letter alert pending |
| Backups + restore drill | ✅ Hosted database verified (2026-12-07); keep rehearsing recovery |
| Migrations single-runner | ✅ Done (advisory lock) |
| Quota enforcement under bursts | ✅ Charge-first AI calls with refunds, one-minute transcription deposit, per-user in-flight cap (2026-12-01). Categorization degrades to the fallback folder when AI quota is spent; meal extraction is charged before ASR |
| Capture pipeline atomicity | ✅ Note + clip link + transcript in one transaction (2026-12-01) |
| Direct-to-S3 uploads bounded | ✅ Signed ContentLength + per-user pending caps (2026-12-01) |
| Account export memory | ✅ Streamed to a temp file, audio streamed from S3 (2026-12-01) |
| Tag page pagination | ✅ SQL LIMIT/OFFSET + exact total, no full materialisation (2026-12-01) |
| SQLite semantic search | ✅ Bounded scan of recent embeddings (2026-12-01) |
| Structured logging + request IDs | ❌ Ongoing |
| Lazy OpenAI clients (don't block boot) | ❌ Ongoing |
| JWKS throttle | ❌ Ongoing |

### P2
| Item | Status |
|---|---|
| Pagination / virtualization | ✅ Notes/tags/digests/ask (2026-11-25); library cursor pending |
| Focus management / keyboard rows | ✅ Drawers + rows (2026-11-25); j/k pending |
| Toasts instead of native dialogs | 🟡 ConfirmDialog shipped; undo toasts pending |
| Offline handling | 🟡 Notes queue + banner (2026-11-25); meals/vinyl pending |
| Export | 🟡 JSON + Markdown ZIP + audio when enabled (PDF pending) |
| Design-token cleanup / dark mode | ✅ Done |
| Nav simplification | ✅ Today/Library IA (2026-11-25) |
| Retention/pruning | 🟡 Partial (analytics 365d done; token usage and Ask history pending) |
| `jobs` table + idempotency keys | ❌ Ongoing |
| Transcript entity | ✅ Done (2026-11-10) |

---

## How we work through it

**Cadence**
- **Monday:** pick one phase slice; write the acceptance criteria in the PR description.
- **Tuesday–Thursday:** implement, test, migrate up/down, docs.
- **Friday:** deploy, watch `/admin` and Sentry for 24h, then mark the slice Done.
- **No mixed PRs.** Reliability and product changes ship separately.

**Definition of done (every slice)**
1. Backend tests pass (`690` today); CI gate is ≥50%, target stays ≥80%.
2. Frontend lint, format, tests (`101` today), and production build pass.
3. Migration verified `upgrade head` **and** `downgrade` on SQLite; Postgres CI job green.
4. New env vars documented in `.env.example` and `docs/railway-deployment.md`.
5. `/api/health/ready` is 200 after deploy.
6. `/admin` shows no new error spike for 24h.
7. A rollback path exists (previous release or reversible migration).

**Verification commands**
```bash
cd backend && uv run ruff check app/ tests/
cd backend && uv run python -m pytest tests/ -q
cd backend && DB="$(mktemp -d)/c.db" && DATABASE_URL="sqlite:///$DB" uv run alembic upgrade head
cd frontend && pnpm run lint && pnpm run format:check && pnpm run test:run && pnpm run build
```

---

## Decisions already made

| Decision | Rationale |
|---|---|
| Manual notes use `model_version="manual"` and `confidence=1.0` until Phase 3 | Ships provenance now without a schema round-trip; `source` replaces it cleanly. |
| Problem reports commit before email | A broken mail path must not lose the report. |
| Admin auth by Clerk user id, not email | Email is mutable and not an authorization boundary. |
| Ops digest is silent on quiet days | Daily all-clear trains the admin to ignore the channel. |
| Readiness fails on stale worker only in production-like envs | Tests and local dev have no worker. |
| Soft delete, not immediate purge, in Phase 3 | Recovery beats disk savings; a purge job handles retention. |
| External monitor + Sentry are configuration, not a feature | They must live outside the app they monitor. |
| Review replaces Summaries as the reflection surface | One retrieval contract and one history; Ask is the on-demand version of the same loop. |
| MCP worker start command is explicit | The backend `Procfile` starts the web app; the worker service must run `python -m app.services.note_embedding_worker`. |
| Reviews store citation metadata, not note bodies | The note is the source of truth; a review should not become a second copy of it. |

---

## Honest risks

1. **Recovery evidence ages.** Verify a recent archive and isolated restore before destructive migrations. Review the backup schedule and recovery key custody after changing the deployment.
2. **Railway single replica.** Deploys are brief outages. Two replicas require moving the worker to a single service or leader lock.
3. **Migration drift is tolerated but not fixed.** `alembic check` remains report-only until the duplicate indexes and vector types are reconciled in Phase 4.
4. **AI cost and model access can change.** Keep fallbacks and per-user caps; never let a retry loop bill silently.
5. **The admin channel is still app-dependent.** `/api/health/ready` only helps if something outside Railway checks it. That is a Week 1 setup task, not code. The same is now true of `/api/health/mcp`.
6. **Scope pressure is the main risk.** The review loop and the trust work matter more than another domain. Resist adding features before the review and Ask evals are routine.
7. **Review quality is evaluated on invariants, not human judgment.** The eval proves citations, empty periods, and caps; it does not prove the review is wise or useful. Read real reviews before trusting the numbers.

---

## What "world's greatest" means here

Not the most features. The most **trustworthy capture and recall**:

- Capture works offline for notes on a phone, with a mic or keyboard; meals/vinyl next.
- Nothing is lost: drafts, revisions, soft delete, durable reports.
- Every answer and every weekly review points at the exact note, meal, or record it came from, and one click opens it.
- The review says what changed and what is still open, or says the evidence is too thin.
- The owner knows within minutes when something breaks.
- A user can export their notes, tasks, meals, and records and delete the account.

That is the bar. Everything above is sequenced to reach it, with the trust work first.
