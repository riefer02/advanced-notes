# Contributing Guide

Detailed conventions, commands, and workflow notes for working in this repository. `AGENTS.md` is the concise entry point; this document goes deeper.

## Project Overview

Chisos is a personal productivity platform. It started as an AI-powered notes app and has grown to include meal tracking, task management, and a vinyl record collection. Full-stack monorepo with a Flask/Python backend and React/TypeScript frontend.

## Commands

### Development
```bash
make dev                 # Start both backend and frontend
make backend             # Start only Flask (http://localhost:5001)
make frontend            # Start only Vite (http://localhost:5173)
```

### Backend
```bash
cd backend && ./run.sh                           # Start Flask dev server
cd backend && uv sync                            # Install dependencies
cd backend && uv add <package>                   # Add new dependency
cd backend && uv run python -m pytest tests/    # Run test suite
cd backend && uv run python -m pytest -x tests/ # Run tests, stop on first failure
```

### Frontend
```bash
cd frontend && pnpm dev         # Start Vite dev server
cd frontend && pnpm build       # Production build with type checking
cd frontend && pnpm lint        # ESLint (zero-warning policy)
```

### Database Migrations
```bash
cd backend && uv run alembic upgrade head                          # Apply migrations
cd backend && uv run alembic revision --autogenerate -m "message"  # Create migration
```

## Architecture

### Tech Stack
- **Backend**: Flask + Python 3.11+ + SQLAlchemy + OpenAI API
- **Frontend**: Vite + React 18 + TypeScript + TanStack Router + TanStack Query + Tailwind CSS v4 + shadcn/ui (New York style)
- **Auth**: Clerk JWT (all endpoints except `/api/health` require auth)
- **Database**: SQLite (dev) / PostgreSQL (prod)
- **Package Management**: `uv` (backend), `pnpm` (frontend)

### Key Directories
- `backend/app/routes/` - REST API blueprints (one module per feature)
- `backend/app/services/` - Business logic (storage, AI categorization, embeddings, S3, usage tracking, extractors)
- `backend/app/services/storage/` - Storage facade + per-feature mixins
- `backend/app/services/usage_tracking.py` - Rate limiting and API usage tracking
- `backend/app/services/s3_audio.py` - Core S3 operations (shared by all S3 features)
- `backend/app/services/s3_vinyl.py` - Vinyl image S3 helpers (delegates to s3_audio)
- `backend/app/services/s3_avatar.py` - Avatar image S3 helpers (delegates to s3_audio)
- `backend/app/database.py` - SQLAlchemy models (source of truth for schema)
- `frontend/src/routes/` - TanStack Router file-based routes
- `frontend/src/components/` - React components
- `frontend/src/lib/api/` - Type-safe API client (`core.ts` auth/request helpers + feature modules)

### Patterns

**User Isolation**: All database tables have `user_id` column. All queries filter by authenticated user from JWT `sub` claim. Storage layer methods require `user_id` as first parameter.

**Backend Auth**: Routes use `@require_auth` decorator → extract `user_id = g.user_id` → pass to storage methods.

**Dependency Injection**: Services accessed via `get_services()` from `app.extensions["services"]`. Tests can override the container to inject fakes.

**Testing Seam**: When `app.config["TESTING"] == True`, authenticate with `X-Test-User-Id` header instead of Clerk JWT.

**Rate Limiting**: Routes that call OpenAI APIs use `@require_quota(service_type)` decorator. Returns 429 when monthly quota exceeded. Service types: `"transcription"` (100 min/month) and `"ai_calls"` (500 calls/month for chat/categorize/summarize).

**S3 File Uploads**: Browser clients upload files to the backend via multipart form data. The backend uploads to S3 server-side (`put_object_bytes`). Never use presigned PUT URLs for browser uploads (CORS issues). Presigned GET URLs are generated at response time for viewing. See `docs/audio-clips-s3.md` for the full pattern.

**External Service Timeouts (CRITICAL)**: Every boto3/HTTP client MUST have explicit timeouts. With 4 sync gunicorn workers, a single hung external call (SES, S3, etc.) without a timeout can deadlock the entire app. Best-effort services (email, analytics): `connect_timeout=5, read_timeout=5, retries=1`. Core services (S3): `connect_timeout=10, read_timeout=30, retries=2`. See [`docs/archive/deployment-lessons.md`](./archive/deployment-lessons.md) §5 for the full incident writeup.

**Backend Error Responses**: Always use the `api_error(message, status_code)` helper in `routes/_helpers.py` for error responses. Never use raw `jsonify({"error": ...}), status` — the helper ensures consistent JSON error format across all endpoints.
```python
# Good
return api_error("Not found", 404)

# Bad — do NOT do this
return jsonify({"error": "Not found"}), 404
```

**Frontend API Calls**: All API functions in `api.ts` must use the generic helpers — never raw `fetch()`:
- `apiRequest<T>(method, endpoint, options?)` — for JSON requests (GET, POST, PUT, DELETE). Handles auth headers, error parsing, and JSON serialization automatically. Supports `params` (query string), `body` (JSON payload), and `headers` options.
- `apiUpload<T>(endpoint, formData, method?)` — for file uploads via `FormData`. Handles auth headers and error parsing. Method defaults to POST (use PUT for updates like avatar upload).
- `audioFormData(audioBlob, filenamePrefix)` — shared helper for building audio upload FormData with correct MIME type detection.
```typescript
// Good — JSON request
return apiRequest<Note>('GET', `/api/notes/${noteId}`)

// Good — JSON request with params
return apiRequest<NotesResponse>('GET', '/api/notes', { params: { folder, limit } })

// Good — JSON request with body
return apiRequest<AskResponse>('POST', '/api/ask', { body: { query, max_results } })

// Good — file upload
return apiUpload<TranscriptionResponse>('/api/transcribe', audioFormData(audioBlob, 'recording'))

// Bad — do NOT use raw fetch()
const response = await fetch(`${API_BASE_URL}/api/notes`, { headers: await getAuthHeaders() })
```

**Query Invalidation Helpers**: Each hook file (`useMeals.ts`, `useNotes.ts`, `useVinyl.ts`, `useTodos.ts`) has `invalidateXQueries(queryClient)` and optionally `invalidateDeletedXQueries(queryClient, id)` helpers at the top. All mutation `onSuccess` handlers must use these helpers instead of inline `queryClient.invalidateQueries()` calls. When adding a new feature's hooks, follow this pattern:
```typescript
function invalidateXQueries(queryClient: QueryClient) {
  queryClient.invalidateQueries({ queryKey: ['x'] })
  queryClient.invalidateQueries({ queryKey: ['xRelated'] })
}
```

**Shared Audio Transcription**: The `_transcribe_audio_clip(user_id, svc, endpoint)` helper in `routes/_helpers.py` handles the full audio lifecycle (request parsing → pending clip → S3 upload → transcription → error cleanup → usage recording → mark ready). Both `transcribe()` and `transcribe_meal()` use it. Any future transcription endpoint should use this helper and only add post-transcription logic (e.g. categorization, extraction). Raises `_AudioTranscriptionError` for validation failures.

**Feature Modules**: Each major feature has its own set of files following the same pattern:
- ORM models in `database.py`
- Pydantic DTOs in `services/models.py`
- Storage methods in the matching `services/storage/<feature>.py` mixin
- Service class in `services/` (e.g. `meal_extractor.py`, `vinyl_extractor.py`)
- Registered in `services/container.py`
- API endpoints in `routes/<feature>.py`
- Frontend types + API functions in `lib/api/<feature>.ts`
- TanStack Query hooks in `hooks/`
- Components in `components/`
- File-based route in `routes/`

### Frontend UI Components (shadcn/ui)

**Stack:** Tailwind CSS v4, shadcn/ui (New York style), Radix UI primitives, class-variance-authority (CVA).

**Configuration files:**
- `frontend/components.json` — shadcn CLI config (style, aliases, base color)
- `frontend/src/index.css` — Tailwind v4 theme (OKLch CSS variables, `@theme inline` block)
- No `tailwind.config.ts` — Tailwind v4 configures entirely via CSS

**Installed components** (in `frontend/src/components/ui/`):
button, card, badge, tabs, input, textarea, dropdown-menu, alert, label, select, switch, separator, dialog, command, SlideOver (custom)

**Adding a new shadcn component:**
```bash
cd frontend && pnpm dlx shadcn@latest add <component-name>
```
After install, **add `React.forwardRef`** to any component that Radix uses with `asChild` (e.g. triggers, content wrappers). React 18 requires explicit `forwardRef`; shadcn targets React 19 which auto-forwards refs. Already fixed: Button, DropdownMenuTrigger, DropdownMenuContent. Check new components and apply the same pattern if needed.

**Adding custom color tokens** (e.g. `warning`, `success`):
1. Define CSS variables in `:root` and `.dark` blocks in `src/index.css`
2. Register with Tailwind in the `@theme inline` block: `--color-warning: var(--warning);`
3. Use in components: `className="bg-warning text-warning-foreground"`

**Key conventions:**
- **Always use existing shadcn/ui components** (Button, Input, Card, etc.) instead of raw HTML elements like `<button>`, `<input>`, `<div role="dialog">`. This keeps styling consistent and avoids reinventing padding, borders, focus rings, etc. If a shadcn component exists for the job, use it.
- Import from `@/components/ui/<name>` (path alias `@/` → `src/`)
- Use `cn()` from `@/lib/utils` for className merging (clsx + tailwind-merge)
- Use CVA (`class-variance-authority`) for component variants
- Components are source code you own — edit them directly, don't wrap
- Semantic color tokens (`bg-primary`, `text-muted-foreground`) preferred over raw colors (`bg-gray-900`) for new code

### Usage Tracking

All OpenAI API calls are tracked for billing/analytics:

**Database Tables:**
- `token_usage` - Individual usage records (tokens, audio duration, estimated cost)
- `usage_quotas` - Per-user limits and tier info

**API Endpoints:**
- `GET /api/usage` - Current month's usage summary and quota status
- `GET /api/usage/history` - Paginated usage history

**Rate-Limited Endpoints:**
- `POST /api/transcribe` - transcription quota
- `POST /api/meals/transcribe` - transcription quota
- `POST /api/summarize` - ai_calls quota
- `POST /api/ask` - ai_calls quota
- `POST /api/vinyl/extract-photos` - ai_calls quota
- `POST /api/vinyl/<id>/extract` - ai_calls quota

**Default Limits (Free Tier):**
| Resource | Monthly Limit |
|----------|---------------|
| Transcription | 100 minutes |
| AI calls | 500 calls |

## Verification Before Finishing (REQUIRED)

**ALWAYS run these checks before committing or pushing code. CI will fail otherwise.**

### Backend changes:
```bash
cd backend && uv run ruff check app/ --fix      # Fix lint issues
cd backend && uv run python -m pytest tests/    # Run all tests
```

### Frontend changes:
```bash
cd frontend && pnpm lint                        # ESLint (zero-warning policy)
cd frontend && pnpm format:check                # Prettier formatting
cd frontend && pnpm test:run                    # Run Vitest tests
cd frontend && pnpm build                       # TypeScript + production build
```

### Full verification (run all):
```bash
# Backend
cd backend && uv run ruff check app/ --fix && uv run python -m pytest tests/

# Frontend
cd frontend && pnpm lint && pnpm format:check && pnpm test:run && pnpm build
```

## Testing

### Backend Tests
```bash
cd backend && uv run python -m pytest tests/              # Run all tests
cd backend && uv run python -m pytest tests/ -x          # Stop on first failure
cd backend && uv run python -m pytest tests/ -k "search" # Run tests matching keyword
cd backend && uv run python -m pytest tests/ -v          # Verbose output
cd backend && uv run python -m pytest tests/ --cov       # With coverage report
```

**Writing Backend Tests:**
- Use pytest fixtures from `conftest.py` or define in test file
- Use `X-Test-User-Id` header for auth in test client requests
- Create fake service classes (e.g., `_FakeEmbeddings`, `_FakeUsageTracking`) to avoid external API calls
- When creating `Services` container in tests, include all required fakes including `usage_tracking`
- Tests are in `backend/tests/` - see `test_happy_path.py` for comprehensive examples

### Frontend Tests
```bash
cd frontend && pnpm test             # Run tests in watch mode
cd frontend && pnpm test:run         # Run tests once
cd frontend && pnpm test:coverage    # Run with coverage
```

**Writing Frontend Tests:**
- Use Vitest + React Testing Library
- Test files: `*.test.tsx` alongside components or in `__tests__/` directories
- Mock hooks with `vi.mock()` when testing components that use TanStack Query
- Use `screen.getByRole()`, `screen.getByText()` for accessible queries
- See `EmptyState.test.tsx`, `QueryStateRenderer.test.tsx` for examples

## Linting & Formatting

### Backend
```bash
cd backend && uv run ruff check app/         # Lint Python code
cd backend && uv run ruff check app/ --fix   # Auto-fix issues
cd backend && uv run mypy app/               # Type check
```

### Frontend
```bash
cd frontend && pnpm lint             # ESLint check
cd frontend && pnpm format           # Format with Prettier
cd frontend && pnpm format:check     # Check formatting
```

## Code Organization Guide

### Adding a New API Endpoint
1. Add route in the matching `backend/app/routes/<feature>.py` blueprint with `@bp.get/post/put/delete` and `@require_auth`
2. If endpoint calls OpenAI, add `@require_quota("transcription")` or `@require_quota("ai_calls")` decorator
3. Use `api_error(message, status)` for ALL error responses — never raw `jsonify({"error": ...})`
4. If the endpoint involves audio transcription, use `_transcribe_audio_clip()` helper
5. Add storage method in the matching `backend/app/services/storage/<feature>.py` mixin (follow user_id pattern)
6. Add Pydantic models in `backend/app/services/models.py` if needed
7. If tracking usage, call `svc.usage_tracking.record_usage(...)` after successful API call
8. Add API function in `frontend/src/lib/api/<feature>.ts` using `apiRequest<T>()` or `apiUpload<T>()` — never raw `fetch()`
9. Add TanStack Query hook in `frontend/src/hooks/` with invalidation helpers at the top of the file

### Adding a New Service
1. Create service class in `backend/app/services/`
2. Register in `backend/app/services/container.py`
3. Access via `svc = get_services()` in routes

### Adding a New Frontend Component
1. Create component in `frontend/src/components/`
2. Use `QueryStateRenderer` for loading/error states (with `ListLoadingSkeleton` and `EmptyState`)
3. Use `EmptyState` for empty content states
4. Add TanStack Query hooks in `frontend/src/hooks/` — include `invalidateXQueries()` helpers, use `apiRequest`/`apiUpload` in the API layer
5. Use shadcn/ui primitives (Button, Input, Alert, Card, etc.) instead of raw HTML elements
6. Import from `@/components/ui/<name>`

### Adding a New Route (Frontend)
1. Create file in `frontend/src/routes/` (file-based routing)
2. Run `pnpm dev` to regenerate route tree
3. Routes are auto-registered by TanStack Router

## Common Debugging Tips

### Backend
- Check `backend/.env` has `OPENAI_API_KEY` set
- For 401 errors: verify Clerk domain config or use `X-Test-User-Id` header in tests
- SQLite DB at `backend/.notes.db` (can delete for fresh start in dev)
- **After adding/modifying database models or creating new migrations**, always run `cd backend && uv run alembic upgrade head` before finishing. Tests use a fresh in-memory DB so they pass without migrations, but the local dev SQLite DB will be out of date and cause runtime errors.

### Frontend
- Check browser console for API errors
- Verify `VITE_CLERK_PUBLISHABLE_KEY` in `frontend/.env.local`
- TanStack Query DevTools available in dev mode (bottom-right corner)

## Continuous Integration

GitHub Actions workflows run automatically on PRs and pushes to `main`:

### Backend CI (`.github/workflows/ci-backend-tests.yml`)
- Triggers on changes to `backend/**`
- Runs ruff linting with GitHub annotations
- Runs pytest with coverage (minimum 50% required)
- Uploads coverage report as artifact

### Migrations CI (`.github/workflows/ci-migrations-postgres.yml`)
- Tests Alembic migrations against PostgreSQL

### Frontend CI (`.github/workflows/ci-frontend-tests.yml`)
- Triggers on changes to `frontend/**`
- Runs ESLint
- Checks Prettier formatting
- Runs Vitest with coverage
- Builds production bundle
- Uploads coverage report as artifact

### Test Coverage Requirements
- **Backend**: 50% minimum (currently ~76%)
- **Frontend**: No minimum (currently testing key utility components)

### Test Files
- `backend/tests/test_api_routes.py` - Audio clip endpoint tests
- `backend/tests/test_happy_path.py` - Comprehensive API endpoint tests
- `backend/tests/test_meals.py` - Meal tracking endpoint tests
- `backend/tests/test_vinyl.py` - Vinyl collection endpoint tests
- `backend/tests/test_sharing.py` - Sharing, profiles, friendships, username & avatar tests
- `frontend/src/components/*.test.tsx` - Component unit tests
- `frontend/src/routes/settings.test.tsx` - Settings page tests

## Deployment

Production runs on Railway via `backend/Procfile`:
```
web: python migrate.py && gunicorn -w 4 -b 0.0.0.0:$PORT --timeout 120 --graceful-timeout 30 wsgi:app
```
Migrations run automatically before the app starts. Entry point is `backend/wsgi.py`.

## Environment Variables

Backend (`backend/.env`):
- `OPENAI_API_KEY` - Required for transcription and AI
- `CLERK_DOMAIN` - JWT issuer domain
- `DATABASE_URL` - PostgreSQL connection string (prod); omit for SQLite (dev)
- `AUDIO_CLIPS_ENABLED` - Feature flag for S3 audio storage
- `S3_BUCKET`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` - S3 storage (required for audio clips and vinyl images)
- `SES_REGION` - AWS SES region (default: us-east-2)
- `SES_SENDER_EMAIL` - Verified SES sender address (falls back to ADMIN_EMAIL)
- `SES_ACCESS_KEY_ID`, `SES_SECRET_ACCESS_KEY` - SES credentials (fall back to AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY)
- `ADMIN_EMAIL` - Recipient for feedback notifications

Frontend (`frontend/.env.local`):
- `VITE_CLERK_PUBLISHABLE_KEY` - Clerk public key
- `VITE_API_URL` - Backend URL (default: http://localhost:5001)

## Additional Documentation

See `docs/` for detailed guides:
- `audio-clips-s3.md` - S3 storage patterns, upload flows, and best practices for adding new S3-backed features
- `authentication.md` - Clerk JWTs, route protection, admin auth, and MCP credentials
- `railway-deployment.md` - Production deployment
- `review.md` - Review windows, `/api/reviews`, and the review eval
- `roadmap.md` - Current status; `archive/semantic-organization-spec.md` - original semantic search spec (historical)
- `sharing-architecture.md` - Sharing system, profiles, usernames, avatars, friendships
- `archive/` - Historical implementation, router, and migration snapshots
