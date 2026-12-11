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
- **Build:** Installs Python dependencies from `requirements.txt`. Keep it in sync with `uv.lock`.
- **Language:** Python 3.11+ (CI targets 3.11)

### 2. Frontend Service

- **Root Directory:** `/frontend`
- **Build:** `pnpm run build` (outputs to `dist/`)
- **Serve:** Caddy static server (Railway default)
- **Language:** TypeScript + React

### 3. PostgreSQL Database

- **Type:** PostgreSQL with pgvector
- **Version:** Use PostgreSQL 18 for parity with the repository's deployment tests
- **Connection:** Set `DATABASE_URL` to the database service's private URL, such as `${{Postgres.DATABASE_URL_PRIVATE}}` when that is the service name and variable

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
| `DATABASE_URL`         | Private service reference          | PostgreSQL connection for migration and runtime |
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
- **`backend/app/services/storage/`** - SQLAlchemy storage layer (SQLite + PostgreSQL with FTS)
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
- **Before a destructive migration:** take an encrypted backup and verify a
  restore in an isolated database. [Backup and recovery](./incident-runbook.md#4-postgresql-backup-and-recovery)
- **Rollback after a successful migration:** do **not** use one-click rollback
  with the old start command; the old release’s Alembic cannot resolve the new
  head. Either override its start command to skip `python migrate.py`, or deploy
  a code revert that keeps the new migration files.

The storage layer (`backend/app/services/storage/`) configures the SQLAlchemy
engine, enabling SQLite+FTS5 locally and PostgreSQL `tsvector` search in
production based on `DATABASE_URL`.

### Private database cutover

1. Inventory the API, workers, gateway, backup job, and operator connections.
   Confirm each Railway service can reach the database's private endpoint in
   its environment. Keep the gateway and worker on their restricted roles.
2. Verify an isolated backup restore. Point the app's `DATABASE_URL` at the
   private endpoint and redeploy. Confirm the migration log, `/api/health/ready`,
   and a disposable authenticated application check. Confirm the gateway's
   `/readyz` when MCP is enabled.
3. After the older deployment has drained and remaining clients have moved,
   remove the database TCP proxy and repeat the readiness checks. Keep any
   temporary rollback DSN in secret storage during the change. [Railway private networking](https://docs.railway.com/networking/private-networking)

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

### MCP gateway staging

The repository includes an opt-in gateway, credential routes, audit history,
and a staging template. Operators supply their own domains, credentials, and
allowlisted accounts. The hosted Chisos endpoint is an enrolled pilot.

The [staging configuration](../.railway/railway.ts) provisions the gateway,
a Flask web API, a private verifier, a private embedding worker, and a
private pgvector database in `mcp-staging`. Review the plan before applying
it. The staging gateway and Flask API accept only the development Clerk
subject configured in `MCP_PILOT_SUBJECT` on the verifier.

Reuse this staging environment for release checks. Review its service usage
with `railway usage projects --project advanced-notes`.

```bash
cd .railway
pnpm install --frozen-lockfile
railway config plan --environment mcp-staging
railway config apply --environment mcp-staging
```

Upload a clean backend artifact containing the app, dependency files,
Alembic, and the staging bootstrap and grant scripts. The gateway module
starts with `python -m app.mcp_gateway`. The staged configuration uses
`/healthz` as the Railway probe. With the gateway disabled, `/healthz` returns
200, `/readyz` returns 503, and note access is unavailable.

To deploy the private verifier, include `alembic/`, `alembic.ini`, and
`migrate.py` at the backend upload root alongside `bootstrap_mcp_staging.py`,
`provision_mcp_read_role.sql`, and `provision_mcp_write_role.sql`.
The [bootstrap script](../scripts/bootstrap_mcp_staging.py) runs migrations
and provisions [the read role](../scripts/provision_mcp_read_role.sql) from
the verifier's staging `DATABASE_URL`. Set the database owner's password
and the separate `MCP_PILOT_READ_ROLE_PASSWORD` through Railway. The gateway
uses the read role's private connection URL for `MCP_DATABASE_URL`.
It also needs a random `MCP_CURSOR_SIGNING_KEY` and the staging
`MCP_RESOURCE_URL`, `MCP_CLERK_ISSUER`, and `MCP_WEB_ORIGIN` values.

Package a committed revision from the repository root. Use the same
backend artifact for the gateway, verifier, web API, and embedding worker
and include the full revision in each deployment message.

```bash
revision=$(git rev-parse HEAD)
upload=$(mktemp -d)
git archive "$revision" \
  backend/app backend/alembic backend/alembic.ini backend/migrate.py \
  backend/pyproject.toml backend/requirements.txt backend/uv.lock \
  backend/README.md backend/wsgi.py scripts/bootstrap_mcp_staging.py \
  scripts/provision_mcp_read_role.sql scripts/provision_mcp_write_role.sql \
  | tar -x -C "$upload"
cp "$upload"/scripts/* "$upload/backend/"

railway up "$upload/backend" --path-as-root --service mcp-verifier \
  --environment mcp-staging --message "MCP ${revision}"
```

On the private verifier, enable `MCP_PRIVATE_VERIFIER_ENABLED=1` and
configure the development Clerk secret, the same resource URL, and the
space-separated `MCP_OAUTH_CLIENT_IDS` allowlist. Set a random
`MCP_INTERNAL_VERIFY_SECRET` on both services and point
`MCP_INTERNAL_VERIFY_URL` on the gateway to the Flask service's private
`/internal/mcp/verify` endpoint. Keep the Clerk secret on the verifier. For a
synthetic test note, set `MCP_PILOT_SUBJECT` to the development test user's Clerk
ID before deploying the verifier.

Configure Clerk to issue opaque access tokens for the exact staging MCP
audience. Once the staging endpoints and secrets are configured, set
`MCP_GATEWAY_ENABLED=1` for the restricted pilot. Verify consent for
`notes:read`, tenant isolation with two accounts, and immediate revocation.
When staging the browser API, also confirm that it rejects the OAuth token.
The pilot configuration exposes read tools until writes are enabled.

#### Enable personal access tokens and writes

1. Set `MCP_STAGING_PROVISION_WRITES=1` on the verifier and deploy it first.
   The pre-deploy bootstrap migrates the database and applies [the write grant
   script](../scripts/provision_mcp_write_role.sql) after the read grants.
   Confirm the bootstrap succeeded before enabling writes. Keep
   `MCP_DATABASE_URL` on the restricted role.
2. Set an independent random `MCP_TOKEN_DIGEST_KEY` of at least 32 bytes on
   the gateway and the authenticated Flask web API. Set `MCP_RESOURCE_URL`
   to the same canonical MCP endpoint on both services. The staging web API
   needs the staging database, development `CLERK_DOMAIN`, and
   `FRONTEND_URL` set to its browser app's exact origin. IaC references the
   verifier's database URL and the gateway's digest key. The private OAuth
   verifier serves its existing internal endpoint separately.
3. Deploy `mcp-embedding-worker` from the same artifact. It runs
   `python -m app.services.note_embedding_worker` with the staging database
   credentials and `OPENAI_API_KEY`. Keep it on the private network. It
   processes the embedding queue and expires old MCP bookkeeping. Watch its
   logs for exhausted embedding retries. Keyword search works as soon as
   the write commits.
4. On the gateway, set a separate random `MCP_IDEMPOTENCY_KEY` of at least
   32 bytes and enable `MCP_WRITES_ENABLED=1`. Keep that key stable across
   replicas and deployments for the full seven-day replay window. Verify
   `/readyz` and smoke-test the tools with the restricted role. OAuth
   clients need each applicable scope explicitly granted in Clerk.
   Per-account request limits default to `MCP_REQUESTS_PER_SECOND=8` with a
   burst of `MCP_REQUESTS_PER_BURST=16` per verified subject. A process-wide
   pre-authentication budget (`MCP_GLOBAL_REQUESTS_PER_SECOND=20`,
   `MCP_GLOBAL_REQUESTS_PER_BURST=40`) covers unauthenticated traffic, and
   the standalone pilot wrapper adds its own tighter budget. Both are per
   process; multiple replicas still need an edge limit.
5. Deploy `mcp-web-api` from the same artifact and generate a Railway HTTP
   domain on port 8080. Check `/api/health/ready`, then enable
   `MCP_TOKEN_ISSUANCE_ENABLED=1`. Run the frontend locally on
   `http://localhost:5173` with the development Clerk publishable key and
   `VITE_API_URL` set to the staging web API. Sign in as the allowed test
   account and use **Settings → Personal access tokens**. Tokens default
   to read access and 30 days, with 7- and 90-day options. Copy the secret
   when it is issued and use it in the `Authorization: Bearer` header on
   `/mcp`. Rotate it by creating a replacement and revoking the old token.

Use one UUID as the `idempotency_key` for each intended write. Retry
with the same key and input within seven days. Create and update require
a key, while Trash and restore also accept one to protect delayed retries
after the note changes state again. Update requires the current note
version. `delete_note` moves a note to Trash and `restore_note` returns it
to the active list. They share the `notes:delete` scope. A write quota
failure returns a tool error with `retry_after` in seconds.

For a staging smoke test, create a token using a synthetic account and
create a note with a unique search term. Replay the request, edit the note,
then move it to Trash and restore it. Replay the original Trash request
and confirm the note is still active. Check the term through `/api/search`
and look for `Note embedding stored.` in the worker log. Revoke the token
in Settings and check that the next bearer request returns `401`.

Run a separate OAuth smoke test with the development pilot client. Assign
`notes:read`, `notes:create`, `notes:update`, and `notes:delete` to that
client in Clerk and consent with the synthetic account. Verify the write
tools, revoke the grant, and confirm the web API rejects the OAuth
access token. To exercise Clerk re-verification for personal tokens, try
creating a new token with a browser session whose first factor was
verified at least ten minutes ago.

Disable writes with `MCP_WRITES_ENABLED=0` and disable new tokens with
`MCP_TOKEN_ISSUANCE_ENABLED=0`. Existing token revocation remains available
through the web API. Keep the migration and receipts during a rollback so
clients can retry when writes resume. After restoring a database backup,
keep the gateway disabled until credential revocations and account deletion
markers have been reconciled.

#### MCP audit history rollout

The production API's `Procfile` applies migration `a8189bdfabd3` before starting
Gunicorn. In staging, the verifier bootstrap applies it. Verify the migration
before rolling the standalone gateway and worker. Reapply
the [write grants](../scripts/provision_mcp_write_role.sql) after the migration
to give the gateway `INSERT` on `mcp_audit_events`. The gateway checks this grant
at `/readyz` when writes are enabled. The web API reads the history under the
account's authenticated session. Gateway access to audit history is append-only.

A private worker using a dedicated runtime role needs `SELECT (id, occurred_at)`,
`INSERT`, and `DELETE` on `mcp_audit_events` plus `UPDATE (revocation_audit_pending)`
on `mcp_personal_tokens` in addition to its credential read grants. The worker runs
revocation reconciliation, audit retention, and credential cleanup in separate
transactions. Confirm that an audited write and replay have distinct outcomes and
that the replay points to the original event. Roll back builds while retaining the
audit table if the audit history must survive.

Audit-producing writes, including replays and unchanged calls, share a per-account
limit of 120 per UTC minute and 2,500 per UTC day. The counters are shared by all
gateway replicas and update with the event. Existing mutation quotas apply to
changed notes.

Use **Settings → MCP activity** for the signed-in account's history. On the
admin Operations page, use **Pending MCP revocation events** to check whether the
worker is keeping up. A growing count or age calls for checking reconciliation
logs and the worker's audit grants. The admin summary contains aggregate counts
and age. Individual audit entries go through the account-scoped history API.

In staging, use a disposable note and a short-lived token. Confirm token issuance
in Settings, create and edit the note through MCP, then repeat the edit with the
same key. Refresh the timeline and verify the replay links to the original edit.
Revoke the token, check that the next tool call is rejected, and remove the note.
Keep account identifiers, deployment credentials, and any private smoke output
in the deployment environment or the local maintainer workspace.

#### One-account production pilot

1. Merge the reviewed revision with MCP traffic controls off. Apply its
   migration through the production migration runner. Enable the dedicated
   database role using the read grant script and add the write grants before
   turning on writes. Deploy the gateway and private worker from the same
   reviewed revision with production-specific secrets, credentials, and the
   exact production resource URL.
2. Set `MCP_ALLOWED_SUBJECTS` to the designated production Clerk user ID on
   both the gateway and the web API. An empty or omitted list denies MCP
   access and issuance. Browser sign-in follows the usual Clerk session
   policy. Keep the worker and database on private networking and apply
   request limits at the public gateway before enabling traffic.
3. Verify the read path with a seven-day `notes:read` token. Then enable
   writes and use a disposable note to test the full staging smoke sequence
   against production. Confirm the worker processes the note and another
   account cannot mint or access MCP. Rehearse the write kill switch and
   verify revocation. Watch gateway errors and the age of queued embedding
   jobs during the pilot.
4. Add `https://<backend-domain>/api/health/mcp` to the external uptime
   monitor and confirm the first `note-embedding-worker` heartbeat after the
   private worker starts. The probe alerts on a stale worker, an aging
   embedding queue, an exhausted job, or a growing revocation backlog.

---

## Deployment Process

### Automatic (Recommended)

1. Open a pull request and wait for the required checks to pass.
2. Merge into `main` to trigger the configured Railway deployments.
3. Verify the deployed revision and service health in Railway.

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

### MCP pilot health

The authenticated web API exposes an unauthenticated probe for the MCP pilot:

```
GET https://<backend-domain>/api/health/mcp
```

It returns `200` while the private embedding worker heartbeat, the embedding
queue, and the revocation-audit backlog are within bounds, and `503` otherwise.
Add it to the external uptime monitor with the same alerting policy as
`/api/health/ready`. Only enable this probe where the private embedding worker
runs; without it, the missing heartbeat keeps the probe at `503`. The public
gateway's `/readyz` remains a separate check for the gateway process and
database schema; the per-subject request budgets are per process, so multiple
replicas still need an edge limit.

Thresholds are environment variables on the API service:

| Variable | Default | Meaning |
| --- | --- | --- |
| `OPS_MCP_EMBEDDING_WORKER_STALE_SECONDS` | `180` | Heartbeat age before the worker is stale |
| `OPS_MCP_EMBEDDING_BACKLOG_SECONDS` | `300` | Oldest due embedding job age before the queue is stale |
| `OPS_MCP_REVOCATION_BACKLOG_COUNT` | `50` | Pending revocation-audit rows before alerting |
| `OPS_MCP_REVOCATION_BACKLOG_SECONDS` | `900` | Oldest pending revocation-audit age before alerting |

The daily operations digest also reports these three signals and sends when any
crosses its threshold. The worker writes its `note-embedding-worker` heartbeat
every minute while running.

---

## Cost Estimate

Estimate infrastructure from your plan, service usage, database volume, and
backup retention. If operators enable MCP, include the gateway and worker.
Estimate model spend from the configured models and measured usage. [Railway pricing](https://docs.railway.com/pricing/plans) · [OpenAI API pricing](https://developers.openai.com/api/docs/pricing)

---

## Useful Commands

```bash
# View logs
railway logs

# Get service URL
railway domain list

# Check which environment variables are configured
railway variables --json | jq -r 'keys[]'

# Set a non-secret variable
railway variables set APP_ENV=production

# Open your linked project's Railway dashboard
railway open
```

---

## Links

- **Railway Dashboard:** https://railway.app/dashboard
- **Railway Docs:** https://docs.railway.app/
- **OpenAI Platform:** https://platform.openai.com/

---

**Last Updated:** November 10, 2025
