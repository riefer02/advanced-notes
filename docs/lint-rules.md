# Lint Rules

Conventions that are enforced by tooling instead of remembered in prompts.

The principle: a recurring review comment is a lint rule waiting to happen. When a
mistake shows up twice, encode it once, give it an actionable message, fix the
existing violations, and let CI hold the line.

## Where rules live

| Layer | File | Scope |
|---|---|---|
| Python lint | `backend/pyproject.toml` (`[tool.ruff.lint]`) | style, imports, `DTZ`, `C90`, bugbear |
| Python types | `backend/pyproject.toml` (`[tool.mypy]`) | advisory baseline; ratchet per module |
| TS/TSX lint | `frontend/eslint.config.mjs` | recommended, hooks, refresh |
| Cross-cutting | `.semgrep.yml` | AST/path rules ruff and eslint cannot express |
| Contracts | `backend/tests/test_auth_coverage.py` | "every route is authenticated" |

Run everything with `make lint && make lint-rules && make test-backend && make typecheck`.

## Adding a rule

1. Find the recurring mistake (search recent review comments and revert commits).
2. Write the narrowest rule that catches it — semgrep for AST patterns, the local
   ruff/ESLint config for everything else.
3. Write the message as an instruction: what is wrong, what to do instead, and where
   the good example lives.
4. Fix every existing violation in the same change, or land it at `WARNING` severity
   with the count recorded in the rule's message.
5. Flip it to `ERROR` when the count is zero. Never add an `ERROR` rule with debt.

### Severity

Every `.semgrep.yml` rule is `ERROR` and CI blocks on all of them; the debt that
kept four of them at `WARNING` has been fixed. If a new rule starts with
existing violations, land it at `WARNING`, fix the sites, then promote it —
never add a blocking rule with debt.

## Rules

### Architecture

| # | Rule | Enforced by |
|---|---|---|
| 1 | No business logic in controllers | review + file budget (not yet automated) |
| 2 | No data access in UI components | convention: `lib/api/*` → hooks → components |
| 3 | No importing another module's private internals | `import-linter` contracts; pure helpers live in `app/lib` |
| 4 | No cycles between features | `import/no-cycle` (frontend) + `import-linter` layers (backend) |
| 5 | No cross-layer imports (`routes → services → storage`) | `make lint-arch` — layers + two forbidden contracts |
| 6 | No ad-hoc external clients outside `services/` | review |
| 7 | Complexity and file-size limits | ruff `C90` at 15, **no suppressed violations**; file budget still manual |
| 8 | Versioned durable workflow names | n/a until a workflow registry exists |

### Data and performance

| # | Rule | Enforced by |
|---|---|---|
| 9 | No database queries in loops | review; the known N+1s are batched (`get_meal_entry_for_users`) |
| 10 | No `SELECT *` in raw SQL | `.semgrep.yml` `python-no-select-star` |
| 11 | Pagination on collection endpoints | `parse_pagination()` + `limit`/`offset`/`has_more`; friends, requests, shares covered |
| 12 | Transactions for multi-step writes | `_session_scope`; destructive paths are single-transaction (`purge_note_with_audio`, `remove_friend_with_revoked_shares`) |
| 13 | No unbounded concurrency | review (`CapacityLimiter` where async) |
| 14 | Timeouts on external calls | review; all current call sites comply |
| 15 | No sync filesystem work in handlers | `services/export_service.py` owns the tmp-file/ZIP lifecycle; routes never touch disk |

### Security and privacy

| # | Rule | Enforced by |
|---|---|---|
| 16 | Auth on every protected route | `tests/test_auth_coverage.py` |
| 17 | Schema validation at API boundaries | `.semgrep.yml` `python-no-raw-json-body`; bodies parsed via `json_object()` / `parse_json(model)` |
| 18 | No sensitive fields in logs | review; recipient addresses replaced by outbox id + count |
| 19 | No raw SQL interpolation | review (all values are bound today) |
| 20 | No hardcoded secrets | env-only `Config` |
| 21 | No env access outside `config.py` | `python-no-env-outside-config`; every setting is a `Config` accessor |
| 22 | No unsanitized HTML | `.semgrep.yml` `ts-no-dangerously-set-inner-html`; `html.escape` for mail |
| 23 | No `eval`/`exec`/dynamic code | `.semgrep.yml` `python-no-eval` |

### Reliability

| # | Rule | Enforced by |
|---|---|---|
| 24 | No empty `except` | `.semgrep.yml` `python-no-bare-except-pass` (WARNING) |
| 25 | No floating promises | review; type-aware `no-floating-promises` planned |
| 26 | Idempotency for payment writes | n/a (no payment surface) |
| 27 | Explicit retry policy | `services/resilience.py` |
| 28 | No silent error swallowing | `.semgrep.yml` `python-no-bare-except-pass` (WARNING) |
| 29 | Listener/subscription cleanup | hooks lint + review |
| 30 | Background jobs handle failure explicitly | review (`email_worker` is the model) |
| 31 | One error taxonomy | `routes/_helpers.api_error*`, `ExternalServiceError` |
| 32 | Structured logging | `.semgrep.yml` `python-no-print-in-app` (WARNING) |

### Design system and frontend

| # | Rule | Enforced by |
|---|---|---|
| 33 | No arbitrary Tailwind values | design tokens in `index.css`; remaining one-offs are `%`/`calc`/`ch`/viewport caps |
| 34 | No hardcoded colors/spacing/type | tokens (`index.css` `@theme`) |
| 35 | No raw form controls where a DS component exists | review |
| 36 | No hardcoded `z-index` | review; scoped to app code, not `components/ui/**` |
| 37 | Accessible labels on interactive elements | `eslint-plugin-jsx-a11y` recommended rules |
| 38 | No duplicated inline SVG icons | `lucide-react`; local rule planned |
| 39 | Loading, empty and error states | `QueryStateRenderer` |

### Code quality

| # | Rule | Enforced by |
|---|---|---|
| 40 | No `any` / unjustified assertions | `tseslint` recommended + `consistent-type-assertions` (no object-literal `as`) |
| 41 | No `ts-ignore` / bare `type: ignore` | `.semgrep.yml` `ts-no-ts-ignore` |
| 42 | No lint-disable without a reason | `reportUnusedDisableDirectives` + review |
| 43 | Skipped tests reference an issue | `.semgrep.yml` `skipped-test-needs-issue-reference` (WARNING) |
| 44 | No placeholder implementations in prod paths | review |
| 45 | No mock data outside tests | review |
| 46 | No deprecated APIs | ruff `B`/`UP`/`DTZ`; `no-deprecated` planned |
| 47 | Named exports | review; TanStack route files excepted |
| 48 | Branded IDs at domain boundaries | planned (`Brand<string, "UserId">`) |
| 49 | Predictable file naming and placement | `hooks/useX.ts`, colocated tests |
| 50 | Colocated unit tests for logic modules | review; budget script planned |
| 51 | One function declaration style | review (`export function` dominates) |

### AI application development

| # | Rule | Enforced by |
|---|---|---|
| 52 | No LLM calls outside the model gateway | `.semgrep.yml` `python-no-direct-model-call`; `chat_json()` is the only call path |
| 53 | Structured output schemas | `chat_json(response_model=...)` requires a pydantic model |
| 54 | Token budgets on model calls | **open** — needs per-endpoint limits (see below) |
| 55 | Execution limits on recursive agents | n/a (no recursive path) |
| 56 | Permission checks for destructive MCP tools | read/write tool split + `required_scope` |
| 57 | Versioned prompt identifiers | `services/prompts.py` registry; `chat_json(prompt_id=...)` + semgrep `python-no-inline-system-prompt` |
| 58 | No hardcoded model names outside the registry | `python-no-hardcoded-model-name`; `Config.OPENAI_*` + `chat_model()`/`vision_model()`/`embedding_model()` |
| 59 | Cost and latency instrumentation | `chat_json()` latency + `TokenUsage`; every model path records tokens, latency and model |

## Conventions that are now code

- **Layers**: `app.lib` (pure helpers) and `app.models` (DTOs) may be imported
  by anything; `routes`/`mcp_gateway` → `services` → `storage` only downwards. A
  direct route→storage import fails `make lint-arch`.
- **Model calls**: `chat_json(response_model, prompt_id=..., user=...)` from
  `openai_provider`. It owns the schema, reasoning override, timeout, usage and
  latency, so services cannot drift. Never call `beta.chat.completions.parse`
  directly (semgrep `python-no-direct-model-call`). Model names come from `Config`
  via `chat_model()` / `vision_model()`.
- **Request bodies**: `json_object()` for an object body, `parse_json(model)` when a
  schema exists. Never call `request.get_json()` in a route — a valid-JSON non-object
  body turns `.get()` into a 500 (semgrep `python-no-raw-json-body`).
- **Time**: `utc_now()` / `utc_today()` from `app.lib.clock`. Never `datetime.utcnow()`
  or `date.today()` (ruff `DTZ`, semgrep `python-no-datetime-utcnow`). Persisted
  timestamps are naive UTC on purpose — SQLite has no timezone type and columns are
  compared against each other.
- **Auth**: `@require_auth` on every route. The coverage test enumerates `app.url_map`,
  so a new public endpoint requires editing `PUBLIC_ENDPOINTS` with a reason.
- **Design tokens**: `text-13`, `text-2xs`, `text-3xs`, `tracking-tightish` and the
  semantic color tokens in `index.css`. Arbitrary `text-[13px]` is a token that has
  not been added yet.

## Open items (need a product decision, not a lint rule)

- **Rule 54 — `max_tokens`.** `chat_json()` does not send a completion limit, so a
  runaway response is bounded only by the provider default and the request budget.
  Limits belong per endpoint (short categorization vs. long digests), so they are a
  deliberate choice rather than a global constant.
- **Account deletion (`purge_user_data`).** Reviewed: `tests/test_account_deletion.py`
  sweeps every table with a `user_id` column and asserts the deleted user has no
  rows and a second user loses none. One table is deliberately retained —
  `mcp_account_states` — as a tombstone (`deleted_at` set) so revoked MCP
  credentials cannot be re-created for the same subject. Do not "clean it up".
