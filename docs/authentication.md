# Authentication

Chisos uses Clerk for sign-in and a short-lived Clerk JWT for every API call.
The backend never trusts a user id from the request body or query string; it
reads the verified `sub` claim and uses that as the tenant key.

## The path of one request

1. **The browser signs in with Clerk.** The React app uses the Clerk SDK and
   renders the sign-in routes in `frontend/src/routes/sign-in.$.tsx` and
   `sign-up.$.tsx`.
2. **The frontend attaches a token.** `AuthTokenBridge` registers a token
   getter, and `getAuthHeaders()` in `frontend/src/lib/api/core.ts` adds
   `Authorization: Bearer <token>` to every API request.
3. **The backend verifies the JWT.** `backend/app/auth.py` checks the issuer,
   signature, expiry, and Clerk JWKS. A failed check returns `401`.
4. **The route receives `g.user_id`.** `@require_auth` sets `g.user_id` from the
   verified `sub` claim. Routes pass that value to services and storage; every
   storage method takes `user_id` as its first parameter.
5. **The response is user-scoped.** Notes, meals, records, todos, sharing,
   analytics, and usage all filter by that id. There is no cross-user read path.

## What is protected

Every route requires `@require_auth` except `/api/health`. The allowlist is
enforced by `backend/tests/test_auth_coverage.py`, which enumerates the Flask
URL map and fails when a route is missing auth without a documented reason.

Admin routes add `@require_admin`. Admin identity is a Clerk user id in
`ADMIN_USER_IDS` (or the single `ADMIN_EMAIL` / `ADMIN_EMAILS` fallback), not an
email address. Email is mutable and is not an authorization boundary.

## Tests

When `app.config["TESTING"] == True`, `require_auth` accepts
`X-Test-User-Id: <user_id>` instead of a real Clerk token. Optional
`X-Test-User-Email` and `X-Test-User-Name` headers mirror the claims used by
profile-bootstrap tests. This seam is test-only; it has no effect in production
or on the MCP gateway.

## MCP

The hosted MCP gateway is a separate service with its own credentials:

- **OAuth** is the baseline for hosted clients. Clerk issues the grant; the
  gateway verifies it through a private verifier over private networking.
- **Personal access tokens** are scoped, revocable bearer tokens for scripts and
  local clients. They are audience-bound to `https://mcp.chisos.xyz/mcp` and do
  not work on browser, admin, export, or token-management routes.
- The gateway and the embedding worker use separate PostgreSQL roles with
  restricted grants. The gateway holds no OpenAI or Clerk secret.

See [the Railway deployment guide](./railway-deployment.md) for the portable
setup and the private operator record for the hosted pilot.

## Configuration

| Variable | Purpose |
|---|---|
| `CLERK_SECRET_KEY` | Backend Clerk API key for verification and admin lookups |
| `VITE_CLERK_PUBLISHABLE_KEY` | Frontend Clerk key |
| `CLERK_DOMAIN` | Clerk issuer host |
| `CLERK_ALLOWED_SUBJECTS` | Optional allowlist for a pilot deployment |
| `ADMIN_USER_IDS` | Comma-separated Clerk user ids allowed to use `/api/admin` |
| `ADMIN_EMAIL` / `ADMIN_EMAILS` | Recipients for operator mail; not an auth boundary |

## Common failures

- **401 on every request after a deploy.** Check the Clerk issuer, the JWKS
  fetch, and whether the frontend and backend point at the same Clerk instance.
- **401 after a long-idle tab.** The frontend signs the user out on a 401 rather
  than leaving a stuck UI; sign in again.
- **403 on `/api/admin`.** The signed-in Clerk id is not in `ADMIN_USER_IDS`.
- **A stranger's note appears.** Treat this as a P0: verify the route passes
  `g.user_id` and the storage method filters by it. The account-deletion and
  isolation tests are the regression net.
