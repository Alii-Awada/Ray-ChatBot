# ADR-0009: Audit fixes and cleanup within the layered architecture

Status: accepted · Date: 2026-12-04 · Keeps: ADR-0005, ADR-0007, ADR-0008

## Context
An audit of the four-layer code base (ADR-0007/0008) found no layer violations and no import
cycles, and tenant isolation correct on every query path. It did find five verified defects,
one setting that had no effect, and a few structural weak spots: a port that imported its own
implementation, a 140-line `run_turn`, duplicated settings and container code, and gaps in
the architecture and RLS tests. This ADR records what was changed, and what was deliberately
left alone. Every fix started from a failing regression test.

## Decision

### Defects fixed
1. **Off-site content was indexed as the tenant's.** The crawler follows redirects, and the
   HTML cleaner adopts `<link rel="canonical">`. A page that redirected to another host, or
   named one as canonical, was stored and cited under the tenant. `IngestionPipeline` now
   indexes a page only if its final URL is on `manifest.allowed_hosts()`
   (`domain.knowledge.documents.on_allowed_host`, also used by the crawler's URL filter). A
   foreign canonical URL is ignored and the page keeps its own URL. This also applies to
   `index-html`: its `--base-url` must be on one of the tenant's hosts.
2. **`X-Forwarded-For` spoofing reset rate limits.** With `TRUST_PROXY_HEADERS=true`, the
   leftmost entry, which the client controls, was used. Now `ThrottleRequests` counts
   `TRUSTED_PROXY_HOPS` entries from the right (default 1), the entry the outermost trusted
   proxy appended. The choice of client address moved from presentation into
   `application/tenancy/rate_limit.py` (`client_address`).
3. **Feedback failed for REST-created conversations.** `/v1/feedback` always used the
   session's first conversation. `FeedbackRequest` has an optional `conversation_id`
   (default: the session's, so the widget is unchanged), and there is a new
   `POST /api/conversations/{id}/messages/{mid}/feedback`. The rule "only an assistant reply
   of this conversation can be rated" moved into the aggregate: `Conversation.rate(...)`
   raises `MessageNotRateable`, which is translated to `MessageNotFound`. That is the same
   404 body as a missing or foreign conversation, so ids still cannot be probed.
4. **Some transport errors skipped the LLM fallback.** `OllamaClient` translated only
   connect, protocol and read-timeout errors. `ReadError`, `WriteError` and `PoolTimeout`
   escaped as raw `httpx` errors, so the gateway never tried the fallback model. Every
   `httpx.HTTPError` is now `ProviderUnavailableError`. The gateway still falls back only
   before any output. A non-JSON `/api/embed` body is a `ProviderResponseError`.
5. **A failed COMMIT could hide its own error.** `TenantTransaction` marked itself finished
   only after a successful commit, so the rollback that follows a failed commit raised and
   replaced the real error. It is now marked finished before the commit is awaited.
6. **`CRAWL_CONCURRENCY` had no effect.** Pages were fetched one at a time. The pipeline now
   fetches them `fetch_concurrency` at a time in batches (`asyncio.TaskGroup`), then indexes
   them one by one in URL order. The report stays deterministic and memory stays bounded.

### Structure
- `TurnEvent` lives in `application/conversation/ports.py`, next to the
  `ChatCompletionService` port that yields it, so the port no longer imports the
  orchestrator. Its `final` event carries a domain `TokenUsage` (no remapping in
  `SendMessage`).
- The strict-scope policy is a pure function, `domain.conversation.guardrails.decide_outcome`,
  tested on its own. The orchestrator gathers the inputs (sources, the scope judge's
  verdict) and acts on the result. Per-turn state is a `_Turn` dataclass instead of nine
  parameters. Event order and content are unchanged: `test_orchestrator.py` passes as
  before.
- `run_turn` lost its unused `user_id`, `scopes` and `locale` parameters. The port never had
  them, and widget visitors are anonymous. Identity will come back with the Phase 2
  `account_lookup` skill, through the port.
- The skill list comes from `SkillsConfig.enabled_names()` (declaration order), and a
  skill's config from `SkillsConfig.block(name)`. Both replace a hard-coded tuple and
  `getattr` calls.
- One `domain.tenancy.manifest.normalize_origin`, which `TenantRegistry`,
  `AuthenticateSession` and `StartSession` call. A characterisation test pins that
  configured origins and `Origin` headers normalize alike.
- `StartSession.execute(widget_key, origin, client)` does admission, tenant binding and
  throttling itself, so the route is thin. Rate limiting raises the application error
  `RateLimited`, which becomes 429 `{"detail": "rate limit exceeded", "code": "rate_limited"}`.
- An unhandled exception becomes a JSON 500 `{"detail": "internal error", "code": "internal"}`
  with its `X-Request-ID`, and the traceback is logged. This happens in the request
  middleware, because Starlette's catch-all handler runs outside it and would drop the
  request id and CORS headers.
- Control characters are removed by `SendMessage` itself (`clean_message`), so every
  delivery adapter gets the same text. The HTTP DTOs call the same function, which keeps
  their 422 for blank input.
- **Settings:** `CommonSettings` holds what both processes read (Ollama, pool size, log
  level). `DATABASE_URL` is required by the chat API and has no default containing a
  password. Ingestion now uses `OLLAMA_TIMEOUT_S`, `OLLAMA_KEEP_ALIVE` and `DB_POOL_MAX`
  too. `init-db` requires `DATABASE_OWNER_URL` and no longer falls back to the app DSN. The
  session secret minimum is 48 characters in both the settings and `SessionIssuer`, as
  documented (`domain.tenancy.session.MIN_SECRET_CHARS`).
- **Containers:** `dependency_injection/common.py` builds the database, the Ollama client
  and the embedder for both containers. `build_services` closes the pool and the client if
  a later step fails.
- **Infrastructure:**
  - ingestion logs as JSON with PII redaction, like the API;
  - chunk upserts use one `executemany` per document;
  - readiness probes time out after 2 s and log which probe failed;
  - `tenant_tx` is built on `tenant_transaction`;
  - `TENANT_TABLES` is the one list used for grants and test cleanup.

### Rules added to `tests/architecture/test_architecture.py`
- No import cycles.
- A frozen allowlist of cross-context imports; `shared` depends on no other context.
- Infrastructure contexts don't import each other; only `dependency_injection` wires them.
- Only the containers and entry points import the containers or the settings.
- `starlette`, `requests`, `aiohttp`, `redis` and `openai` count as I/O libraries
  (infrastructure only).

### Tests added
- RLS for every tenant table: cross-tenant SELECT, UPDATE and DELETE affect nothing, and
  rows cannot be handed to another tenant.
- A catalog check that every table with `tenant_id` forces the `tenant_isolation` policy.
- Postgres repository and unit-of-work tests.
- HTTP tests for 429, the JSON 500, `/readyz` and `X-Request-ID`.
- The shared builders `make_manifest` and `HashEmbedder` moved to `tests/support/factories.py`.

## Not changed, on purpose
- **Logger names** (`orchestrator`, `rag.db`, …) stay as they are. They are in every log
  line and may be queried by name.
- **SSE `final.grounded`** stays a boolean. A stored reply always has one, and the widget's
  type declares `boolean`.
- **`Role` → `"user"`/`"assistant"`** stays an explicit mapping, which keeps the `Literal`
  type.

## Remaining technical debt
- **Exception hierarchy.** Tenancy errors are `PermissionError`s; skill and LLM errors are
  `RuntimeError`s. Unifying them under `ApplicationError` would mostly churn the
  presentation mapping.
- **Vector search for small tenants.** HNSW can return fewer than `top_k` rows for a small
  tenant (`hnsw.iterative_scan` needs pgvector 0.8). The fix changes retrieval results, so
  it needs its own run of `evals/retrieval.py`.
- **Indexes.** `messages_conv_idx`, `conversations_tenant_idx` and `chunks_tenant_idx` are
  redundant, and a `(tenant_id, url)` index on `chunks` is missing. These are schema
  changes, and belong with Alembic (Phase 2).
- **Failed session attempts.** They are not rate-limited, because the limit is per tenant
  and an unknown key has none. This needs a global bucket (with the Redis limiter).
- **SSE.** No keep-alive frames, and no `id:`/`retry:` fields.
- **`min_similarity` and RRF** stay in the Postgres adapter (ADR-0001/0007).
