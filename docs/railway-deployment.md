# Railway Deployment

**Platform:** Railway.app  
**Services:** Flask Backend + Vite Frontend + PostgreSQL  
**Status:** ✅ Deployed

---

## Architecture

```
┌─────────────────────────────────────────────┐
│  Railway Project: chisos                    │
│                                             │
│  ┌─────────────────┐  ┌──────────────────┐ │
│  │ Backend         │  │ Frontend         │ │
│  │ (Flask/Python)  │  │ (Vite/React)     │ │
│  │ Gunicorn        │  │ Static Site      │ │
│  └────────┬────────┘  └────────┬─────────┘ │
│           │                    │           │
│           └──────┬─────────────┘           │
│                  │                         │
│         ┌────────▼────────┐                │
│         │ PostgreSQL      │                │
│         │ (Managed DB)    │                │
│         └─────────────────┘                │
└─────────────────────────────────────────────┘
```

**How it works:**

- Frontend calls Backend API
- Backend uses OpenAI for transcription + categorization
- All notes stored in PostgreSQL
- Auto-deploys on git push to `main`

---

## Services

### 1. Backend Service

- **Root Directory:** `/backend`
- **Start Command:** `python migrate.py && gunicorn -w 4 -b 0.0.0.0:$PORT wsgi:app` (via `Procfile`)
- **Build:** Nixpacks auto-detects Python + `requirements.txt` (generated from `uv.lock`)
- **Language:** Python 3.11+ (CI targets 3.11)

### 2. Frontend Service

- **Root Directory:** `/frontend`
- **Build:** `pnpm run build` (outputs to `dist/`)
- **Serve:** Caddy static server (Railway default)
- **Language:** TypeScript + React

### 3. PostgreSQL Database

- **Type:** Railway Plugin (managed)
- **Version:** Latest PostgreSQL
- **Connection:** Auto-injected via `DATABASE_URL` reference

---

## Environment Variables

### Backend

| Variable               | Value                              | Description                               |
| ---------------------- | ---------------------------------- | ----------------------------------------- |
| `OPENAI_API_KEY`       | `sk-proj-...`                      | OpenAI API key (required)                 |
| `OPENAI_MODEL`         | `gpt-6-luna`                       | Model for categorization                  |
| `OPENAI_REASONING_EFFORT` | `none`                          | "none" override for Luna/Terra/GPT-6 Sol |
| `TRANSCRIBE_MODEL`     | `gpt-transcribe`                   | Model for speech-to-text                  |
| `FLASK_ENV`            | `production`                       | Flask environment                         |
| `APP_ENV`              | `production`                       | Preferred env label; enables prod guards. The `Procfile` defaults it to `production`, and known PaaS markers (`RAILWAY_*`, `RENDER`, `DYNO`, `FLY_APP_NAME`) are treated as production when it is missing, so prod guards fail closed. |
| `CLERK_DOMAIN`         | `your-instance.clerk.accounts.dev` | JWT issuer/JWKS host (required)           |
| `CLERK_SECRET_KEY`     | `sk_live_...`                      | Optional; enables Clerk user deletion after account purge |
| `MEAL_VISION_MODEL`    | `gpt-4.1-mini`                     | Optional; meal photo extraction model     |
| `FRONTEND_URL`         | `https://your-frontend-domain.com` | For CORS (your custom domain)             |
| `DATABASE_URL`         | (auto-set)                         | PostgreSQL connection (reference from DB) |
| `ADMIN_EMAILS`         | `you@example.com`                  | Admin alert recipients (comma-separated)  |
| `ADMIN_USER_IDS`       | Clerk `sub` values                 | Allows `/api/admin/*` and `/admin` page   |
| `OPS_DIGEST_HOUR_UTC`  | `9`                                | Daily ops digest hour (UTC)               |
| `OPS_WORKER_STALE_SECONDS` | `120`                          | Readiness fails if worker is older        |
| `OPS_OUTBOX_STALE_SECONDS` | `900`                         | Readiness fails if outbox is backed up    |
| `SENTRY_DSN`           | `https://...`                      | Optional; enables Sentry error reporting  |
| `WEB_THREADS`          | `4`                                | Gunicorn gthread threads per worker       |

**Model access preflight:** the code defaults change with the deploy. Confirm
the project can use both models before deploying; if either is missing, set the
previous value (`OPENAI_MODEL=gpt-4o-mini` or
`TRANSCRIBE_MODEL=gpt-4o-mini-transcribe-2025-12-15`) until access is granted:

```bash
curl -s https://api.openai.com/v1/models \
  -H "Authorization: Bearer $OPENAI_API_KEY" \
  | jq -r '.data[] | select(.id=="gpt-6-luna" or .id=="gpt-transcribe") | [.id, (.shutdown_date // "none")] | @tsv'
```

### Frontend

| Variable       | Value                             | Description                                             |
| -------------- | --------------------------------- | ------------------------------------------------------- |
| `VITE_API_URL` | `https://your-backend-domain.com` | Backend API URL (your custom domain, no trailing slash) |
| `VITE_CLERK_PUBLISHABLE_KEY` | `pk_live_...`        | Clerk publishable key (required at build time)          |
| `VITE_SITE_URL` | `https://your-frontend-domain.com` | Canonical/sitemap host                                |
| `VITE_ADMIN_EMAIL` | `you@example.com`              | Fallback address for the outage banner                  |

**Note:** all `VITE_*` values are baked into the build. The build now fails if
`VITE_API_URL` or `VITE_CLERK_PUBLISHABLE_KEY` is missing, instead of silently
shipping `localhost` or a blank page. Redeploy the frontend after changing them.

---

## Key Files

### Backend Production Files

- **`backend/Procfile`** - Runs migrations then starts Gunicorn
- **`backend/migrate.py`** - Migration runner script for deployments
- **`backend/requirements.txt`** - Python dependencies (generated from `pyproject.toml`)
- **`backend/app/services/storage.py`** - SQLAlchemy ORM repository (SQLite + PostgreSQL with FTS)
- **`backend/alembic/`** - Database migration files

### Frontend Production Files

- **`frontend/src/vite-env.d.ts`** - TypeScript types for `VITE_API_URL`
- **`frontend/package.json`** - Build script: `tsc && vite build`

---

## Database

### Local Development

- **Type:** SQLite
- **Location:** `backend/.notes.db`
- **Search:** FTS5 full-text search
- **Auto-selected** when `DATABASE_URL` is not set and the environment is not production
- **Migrations:** Run with `uv run alembic upgrade head`

### Production (Railway)

- **Type:** PostgreSQL **with pgvector** (use the “Postgres with pgVector”
  template or a custom image; the default template does not include it)
- **pgvector:** >= 0.8.3 recommended (HNSW + iterative scans)
- **Connection:** Via `DATABASE_URL` environment variable
- **Search:** generated `search_vector` + GIN, `websearch_to_tsquery`, `ts_rank_cd`
- **Required:** in `production`/`prod`/`staging` a missing `DATABASE_URL` is a
  startup error. This prevents an accidental boot on ephemeral SQLite.
  `ALLOW_SQLITE=true` overrides it only for an intentional single-process setup
  (keep `WEB_CONCURRENCY=1` in that case).
- **Migrations:** Run once per deploy via `backend/migrate.py`, which takes a
  PostgreSQL advisory lock (300s), a statement/lock timeout, and a 300s hard
  timeout so a hung migration fails the deploy instead of hanging forever.
- **Healthcheck:** `backend/railway.toml` uses `/api/health` (liveness). Point
  the external uptime monitor at `/api/health/ready`.
- **Before deploying:** take and verify a `pg_dump -Fc`. Phase 4 adds a stored
  generated column (rewrites `notes`) and HNSW indexes.
- **Rollback after a successful migration:** do **not** use one-click rollback
  with the old start command; the old release’s Alembic cannot resolve the new
  head. Either override its start command to skip `python migrate.py`, or deploy
  a code revert that keeps the new migration files.

The storage layer (`backend/app/services/storage/`) configures the SQLAlchemy
engine, enabling SQLite+FTS5 locally and PostgreSQL `tsvector` search in
production based on `DATABASE_URL`.

### Database Migrations

The app uses **Alembic** for database migrations (Django-style autogenerate):

```bash
# Create new migration (autogenerate from models)
cd backend
uv run alembic revision --autogenerate -m "description"

# Apply migrations locally
uv run alembic upgrade head

# View migration history
uv run alembic history
```

**Production:** Migrations run automatically on Railway deployment via the chained startup command in `Procfile`. We moved away from the `release` command to ensure reliability.

---

## Deployment Process

### Automatic (Recommended)

1. Commit changes to `main` branch
2. Push to GitHub: `git push origin main`
3. Railway auto-deploys both services
4. Monitor in Railway dashboard

### Manual (if needed)

```bash
# Backend
cd backend
railway link  # Select backend service
railway up

# Frontend
cd frontend
railway link  # Select frontend service
railway up
```

---

## Testing Locally

### Backend with Gunicorn

```bash
cd backend
uv run gunicorn -w 4 -b 0.0.0.0:5001 wsgi:app
```

### Frontend Production Build

```bash
cd frontend
pnpm run build
pnpm run preview
```

---

## Updating Dependencies

### Backend

```bash
cd backend

# Add new package
uv add package-name

# Regenerate requirements.txt for Railway
uv pip compile pyproject.toml -o requirements.txt

# Commit and push
git add pyproject.toml requirements.txt
git commit -m "deps: add package-name"
git push
```

### Frontend

```bash
cd frontend

# pnpm is the only supported package manager.
# Add new package
pnpm add package-name

# Commit and push (package.json and pnpm-lock.yaml)
git add package.json pnpm-lock.yaml
git commit -m "deps: add package-name"
git push
```

---

## Common Issues

### Frontend build fails with TypeScript error

- **Cause:** Missing type definitions for environment variables
- **Solution:** Check `frontend/src/vite-env.d.ts` exists and includes `VITE_API_URL`

### Backend crashes with "OpenAI API key required"

- **Cause:** `OPENAI_API_KEY` not set or has whitespace/newlines
- **Solution:** Re-set in Railway dashboard as single line, no quotes, redeploy

### CORS errors in browser console

- **Cause:** `FRONTEND_URL` not set on backend or doesn't match frontend domain
- **Solution:** Set `FRONTEND_URL` to exact frontend domain (with https://, no trailing slash)

### Database connection fails

- **Cause:** `DATABASE_URL` reference not added to backend service
- **Symptom:** startup fails with "DATABASE_URL is required in production/staging"
  (the app deliberately refuses to fall back to an ephemeral SQLite file)
- **Solution:** In backend Variables → Add Reference → Select Postgres → DATABASE_URL.
  Only set `ALLOW_SQLITE=true` if you intentionally want single-process SQLite.

### Migration fails on deployment

- **Cause:** Missing dependencies, syntax error, database connection issue, or a
  migration that cannot acquire the advisory lock within 60 seconds
- **Solution:** Check Railway logs with `railway logs`, test migration locally first
  with `uv run alembic upgrade head` (a clean SQLite run is part of CI)

### Frontend can't reach backend API

- **Cause:** `VITE_API_URL` incorrect or has trailing slash
- **Solution:** Set to backend domain without trailing slash, redeploy frontend

---

## Monitoring

### Railway Dashboard

- **Deployments:** View build/deploy logs for each service
- **Metrics:** CPU, memory, network usage
- **Logs:** Real-time application logs (click service → Logs tab)

### OpenAI Usage

- Dashboard: https://platform.openai.com/usage
- Monitor API costs and rate limits

### Custom Domains

- Railway handles SSL/TLS automatically
- DNS propagation takes 5-60 minutes

---

## Cost Estimate

### Railway

- Backend: ~$5-10/month
- Frontend: ~$3-5/month
- PostgreSQL: ~$5/month
- **Total:** ~$13-20/month

### OpenAI API

- Transcription: ~$0.27 per hour of audio (`gpt-transcribe`, $0.0045/min)
- Categorization: $0.10 per 1M input tokens / $0.50 per 1M output tokens
- **Estimated:** $5-10/month moderate use

**Total monthly:** ~$20-30

---

## Useful Commands

```bash
# View logs
railway logs

# Get service URL
railway domain

# Check current environment variables
railway variables

# Set new variable
railway variables --set "KEY=value"

# Open Railway dashboard
open https://railway.app/project/ef02499f-01ab-4da9-91b8-2d0bd26c399a
```

---

## Links

- **Railway Dashboard:** https://railway.app/dashboard
- **Railway Docs:** https://docs.railway.app/
- **OpenAI Platform:** https://platform.openai.com/

---

**Last Updated:** November 10, 2025
