# Embeddable AI Chatbot Platform

A multi-tenant, **read-only** AI assistant that a website embeds with one `<script>` tag.
It answers from the site's public content with citations, links to the right page, suggests
products to order (an "Add to order" card that fills the site's own cart, then the site's
checkout), and hands off to human support. Every skill is listed in [SKILLS.md](SKILLS.md). Ollama is the core LLM runtime.

This repository is the **Phase 1 slice** of the build blueprint: one hard-coded tenant, to
prove answer quality before building multi-tenancy. The tenant boundaries (RLS, origin
binding, per-tenant manifests) are already in place so Phase 2 does not need a rewrite.

## What works today

| Area | Status |
| --- | --- |
| Widget (Preact, Shadow DOM, SSE streaming, citations, 👍/👎, keyboard + screen reader) | ✅ 11 KB gzipped |
| Cart and order lookup (`view_order`): the site shares the visitor's cart and recent orders with the widget, which sends them with each message; the bot reads them as JSON and answers about items, totals and order status (read-only) | ✅ |
| Temporary chat memory: the chat follows the visitor from page to page of the site (per tab, `sessionStorage`), cleared on refresh and when the tab closes | ✅ |
| Chat API: `/v1/branding` (the widget's look, origin-bound, creates nothing), `/v1/session`, `/v1/chat` (SSE), `/v1/feedback` (any of the visitor's conversations), `/healthz`, `/readyz` | ✅ |
| Conversations REST API: `/api/conversations` (create, list, get, delete, archive, messages with SSE replies, rate a reply) | ✅ |
| Tenant resolved server-side from widget key + `Origin`; session token bound to origin | ✅ |
| Skill framework: read-only contract, registry refuses `side_effects=True`, auth/scope filtering, per-call trace | ✅ |
| Skills: `site_search`, `page_navigator`, `suggest_items`, `handoff` (see [SKILLS.md](SKILLS.md)) | ✅ |
| Ordering help: product catalog read from page markup at crawl time, "Add to order" card in the widget filling the site's own cart, Checkout button to the site's order page (server stays read-only) | ✅ |
| Orchestrator: plain tool-calling loop, bounded rounds, source renumbering | ✅ |
| Guardrails: invalid citations dropped, links limited to tenant hosts, images stripped, prompt-injection delimiters | ✅ |
| LLM gateway: Ollama chat (tools + streaming) and embeddings, tiers, pre-output fallback, token caps | ✅ |
| RAG: heading-aware chunker, pgvector + full-text hybrid search (RRF), "I don't know" threshold | ✅ |
| Ingestion: sitemap/robots-aware crawl, HTML cleaning, incremental re-embed by content hash, pruning | ✅ (CLI) |
| Postgres row-level security on every table + explicit tenant filters | ✅ |
| Retrieval eval runner (Recall@k, MRR) + golden-set format | ✅ |
| `account_lookup` + customer JWT/JWKS, admin console, Redis, Arq workers, Playwright fallback crawl, reranker | ⏭ Phase 2+ |

## Architecture

Layered architecture with four layers, each one top-level folder of the repository and one
top-level Python package: `presentation/`, `application/`, `domain/`, `infrastructure/`
(lowercase, as Python packages are). Imports use them directly, e.g.
`from domain.conversation import Conversation`. Inside each layer there is
one module per bounded context: `commerce`, `conversation`, `knowledge`, `llm`, `skills`, `tenancy`,
`shared` (e.g. `domain/conversation.py`), split into sections that keep the former file
boundaries.
The root `pyproject.toml` packages the four layers (`chatbot-platform`); the process entry
points in `services/` are uv workspace members that depend on it. Decisions: ADR-0004
(bounded contexts), ADR-0005 (conversation model), ADR-0006 (one folder per layer), ADR-0007
(strict dependency direction, dependency injection, test layout), ADR-0008 (layers at the
repository root), ADR-0009 (audit fixes, cleanup and remaining technical debt).

| Layer | Folder | Responsibility | Main components |
| :--- | :--- | :--- | :--- |
| **Presentation** | `presentation/` | User interaction and input collection: parse and validate requests, call use cases, shape responses | `http.py`: app factory (`app`), middleware (request id, per-tenant CORS), endpoints (`routes` for the widget, `conversations` for REST), request/response models (`schemas`), session auth and use-case injection (`dependencies`), error → HTTP mapping (`errors`), SSE (`sse`), the `HttpServices` contract (`services`). `cli.py`: the ingestion command line. The Preact widget (`apps/widget`) is the browser client of `http/`. |
| **Application** | `application/` | Orchestration of workflows and use cases; application ports, DTOs and errors | `StartSession`, `SendMessage`, `CreateConversation`, `ArchiveConversation`, `DeleteConversation`, `SubmitFeedback`, `GetConversation(History)`, `ListConversations`, `AuthenticateSession` (→ `AuthenticatedSession` DTO), `ThrottleRequests`, `IngestionService`, `IngestionPipeline`, `HybridRetriever`, `Orchestrator`, `LLMGateway`, `SkillRegistry`, `CheckReadiness`; ports (`application/conversation.py` (ports section), `RateLimiter`, `ManifestSource`, `SchemaInstaller`); errors (`application/conversation.py` (errors section)) |
| **Business/Domain** | `domain/` | Core rules, invariants and data integrity | `Conversation` aggregate and `Message`, value objects (`User`, `TokenUsage`, `ChatbotConfiguration`, `SessionClaims`, `TenantManifest`), domain services (context selection, guardrails, citation renumbering, chunking), domain events and errors, repository and provider ports (`Retriever`, `Embedder`, `ChunkRepository`, `ChatProvider`, `Skill`, ...) |
| **Data Access/Infrastructure** | `infrastructure/` | Persistence, external APIs, configuration, dependency injection | Postgres repositories + unit of work, pgvector chunk store, `Database` + `schema.sql` (RLS), `OllamaClient`, `Crawler`, HTML cleaner, `SessionIssuer` (JWT), YAML manifest loader, built-in skills, logging, `InMemoryRateLimiter`; `configuration/` (env settings); `dependency_injection/` (containers for the chat API and the ingestion CLI) |

### Dependency flow

```text
            services/*/  (process entry points: app.main, ingestion.__main__)
               │  join DI to presentation
       ┌───────┴───────────┐
       ▼                   ▼
  Presentation      Infrastructure ── implements ports of ──┐
       │                   │                                │
       ▼                   ▼                                │
  Application  ◄───────────┘                                │
       │                                                    │
       ▼                                                    │
     Domain  ◄──────────────────────────────────────────────┘
```

- Presentation → Application only. It never imports Domain or Infrastructure: use cases
  return application DTOs and raise application errors (domain rule violations are
  translated at the use-case boundary).
- Application → Domain. It depends on ports, never on adapters.
- Domain → nothing outside the domain; no I/O libraries.
- Infrastructure → Application and Domain abstractions; never Presentation. Only
  infrastructure may use I/O libraries (asyncpg, httpx, JWT, YAML, settings, ...) or stdlib
  I/O and runtime code loading (`importlib`, `subprocess`, `socket`, `sqlite3`,
  `urllib.request`, `http.client`); presentation may also use FastAPI.
- `tests/architecture/test_architecture.py` fails the build on any
  violation, on a module outside the four folders, on relative imports, and on any extra
  module in `services/`. CI also runs mypy strict, which checks that the DI container
  satisfies the presentation contract.

### Dependency injection

Constructor injection, with no framework. Each process has one container in
`infrastructure/dependency_injection.py`:

- Chat API: `build_services(settings)` constructs every long-lived object once (Postgres
  pool, Ollama client, LLM gateway with its model routes, skills, orchestrator, session
  issuer, rate limiter, repositories behind `ConversationDeps`) and returns `AppServices`.
  `chat_api_services(settings)` opens it at startup and closes it at shutdown.
- Ingestion: `build_ingestion_service(settings)` binds `IngestionService`'s ports to the
  YAML manifest loader, the schema installer and a pipeline of crawler + chunk store + Ollama
  embedder.

The entry points join them: `services/chat-api/app/main.py` calls
`create_app(lambda: chat_api_services(settings))`. The presentation layer sees only the
`HttpServices` protocol, which `AppServices` satisfies (mypy checks this at that call).
Per-request objects (the current visitor, use cases) are built by FastAPI dependencies in
`presentation/http.py` from those services. Tests inject fakes the same way:
`create_app(provided_services(fake_services))`.

### Layout

```text
apps/widget/                     Preact widget (Vite → dist/widget.js), client of presentation/http
apps/demo-site/                  demo customer website: React + Vite, one store for cart/orders, prerendered to static HTML
presentation/     http.py (app, middleware, endpoints, schemas, dependencies, errors, SSE)
                  cli.py  (ingestion command line)
application/      <context>.py  use cases, application services, ports, DTOs, errors
domain/           <context>.py  entities, value objects, domain services, events, ports
infrastructure/   <context>.py  repositories, Postgres/pgvector, Ollama, crawler, JWT, YAML
                  schema.sql              tables and RLS (applied by init-db)
                  configuration.py        environment settings
                  dependency_injection.py containers (chat API, ingestion)
tests/
  unit/           domain and application logic on in-memory fakes, by context
  integration/    adapters: Postgres/pgvector + RLS, crawler and cleaner, Ollama client
  presentation/   HTTP API end to end (real FastAPI + Postgres), ingestion CLI
  architecture/   dependency rules
  support/        test doubles (fakes.py: scripted LLM; memory.py: in-memory adapters)
pyproject.toml                   core package (the four layers) + uv workspace root
services/chat-api/app/main.py    entry point: uvicorn --factory app.main:app_factory
services/ingestion-worker/ingestion/__main__.py   entry point: python -m ingestion
specs/data-provider-api.yaml     OpenAPI v0 that customers implement (Phase 2 account_lookup)
evals/                           Golden sets + retrieval eval runner
tenants/                         Tenant manifests (demo-store.yaml)
docs/adr/                        Architecture decisions
infra/                           Dockerfile, DB init, demo website
chatbot.ps1                      Windows launcher (start/stop/status/logs/reindex/test/dev/native/reset)
start-chatbot.cmd                double-click start (stop-chatbot.cmd to stop)
docker-compose.dev.yml           overlay for `chatbot.ps1 dev` (Postgres on 127.0.0.1:5433)
```

## Run it on your Windows PC (quickstart)

Install **Docker Desktop** and (recommended) **Ollama**, then double-click
`start-chatbot.cmd`, or in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\chatbot.ps1 start
```

It creates `.env` (random `SESSION_SECRET`, chat model sized for your GPU), pulls the
models, starts everything, indexes the demo site and opens **http://localhost:8080**.
`.\chatbot.ps1 stop` stops it. Full guide, commands, hot-reload dev mode and
troubleshooting: [docs/LOCAL-WINDOWS.md](docs/LOCAL-WINDOWS.md).

## Quickstart (manual, any OS)

Prerequisite: Docker Desktop (Windows/macOS) or Docker Engine + Compose v2.20+ (Linux).
Nothing else is needed on your machine: Python, Node, Postgres and Ollama all run in containers.

```bash
copy .env.example .env          # macOS/Linux: cp .env.example .env
# edit .env and set SESSION_SECRET to 48+ random characters
docker compose up -d --build
```

Then open **http://localhost:8080** and click the chat bubble.

What `up` does, in order:

| Service | Role | Lifetime |
| --- | --- | --- |
| `postgres` | Postgres 16 + pgvector; creates the non-superuser `chatbot_app` role on first start | long-running |
| `migrate` | applies tables, indexes and row-level-security policies (idempotent) | one-shot |
| `ollama` | only in container mode: Ollama server, models in the `ollama` volume | long-running |
| `ollama-pull` | checks Ollama is reachable, then pulls `qwen3:8b` and `bge-m3` if missing (≈6 GB) | one-shot |
| `demo-site` | nginx serving the demo website, Fern & Fire Pizzeria (a fictional wood-fired pizzeria: menu, prices, pickup/delivery policies and a browser-only test order system; React app in `apps/demo-site`, prerendered), with the widget (both built and tested in the image) | long-running |
| `ingest` | crawls and indexes the demo website (pages in its `sitemap.xml`); later runs only re-embed changed chunks | one-shot |
| `chat-api` | FastAPI on http://localhost:8000 | long-running |

Useful commands:

```bash
docker compose logs -f ollama-pull chat-api   # watch the first model download / API logs
docker compose run --rm ingest                # re-crawl after changing the site or manifest
docker compose --profile test run --rm tests  # lint + full test suite (incl. RLS isolation) in Docker
docker compose down                           # stop (data and models stay in volumes)
docker compose down -v                        # stop and delete data + downloaded models
```

**Ollama: host (default) or container.** By default the containers use the Ollama
installed on your computer at `http://host.docker.internal:11434`, which reuses the
models you already pulled and your GPU; `ollama-pull` adds any missing model. To run
Ollama in Docker instead, follow the "Alternative" lines in `.env.example`
(`COMPOSE_PROFILES=ollama`, `OLLAMA_BASE_URL=http://ollama:11434`). The container's port
is not published, so both can coexist. If `ollama-pull` reports it can't reach a host
Ollama on Windows, check that Ollama is running (`ollama list`); if it is, set the Windows
environment variable `OLLAMA_HOST=0.0.0.0` and restart Ollama.

Only ports 8080 (demo site) and 8000 (API) are published, on 127.0.0.1. Postgres and
Ollama stay inside the Docker network.

**GPU.** In the default host mode, the Ollama installed on your computer uses an NVIDIA GPU
by itself. For Ollama in Docker, add the `docker-compose.gpu.yml` overlay (NVIDIA + Docker
Desktop WSL2 backend, or nvidia-container-toolkit on Linux); `.\chatbot.ps1 start
-ContainerOllama` does this automatically when it finds an NVIDIA GPU. `.\chatbot.ps1 status`
shows how much of each loaded model is on the GPU.

The chat model and `bge-m3` must both fit in GPU memory, or Ollama swaps them on every
question (slow, and model loads can crash on a nearly full GPU). `qwen3:8b` needs a GPU with
8 GB or more; with less, or without a GPU, use `qwen3:4b-q4_K_M` (the launcher picks it).
Avoid the plain `qwen3:4b` tag: it is a thinking-only model whose reasoning leaks into answers.

Development without Docker still works with `uv sync`
and the commented settings at the bottom of `.env.example`. On Windows,
`.\chatbot.ps1 native` runs the whole stack without Docker (needs Postgres 16 + pgvector,
Ollama, uv and Node 22 installed); see [docs/LOCAL-WINDOWS.md](docs/LOCAL-WINDOWS.md).

### Embedding a tenant's site

```html
<script src="https://cdn.example.com/v1/widget.js"
        data-widget-key="pk_..." data-api-url="https://api.example.com" defer></script>
```

The key is public. It only works on origins listed in that tenant's `allowed_origins`.

## Model choices (Ollama)

| Role | Default | Why | Env var |
| --- | --- | --- | --- |
| Chat (all tiers) | `qwen3:8b`, `think: false` | Reliable tool calling in Ollama, good French, fits a 12–16 GB GPU | `OLLAMA_CHAT_MODEL[_SMALL/_LARGE]`, `OLLAMA_THINK` |
| Fallback | none | Tried only if the primary fails before any output | `OLLAMA_FALLBACK_MODEL` |
| Embeddings | `bge-m3` (1024-d) | Multilingual EN/FR, long context | `OLLAMA_EMBED_MODEL`, `EMBEDDING_DIM` |

These are starting points, not results: run the bake-off on the golden set (blueprint
Phase 1) before committing. Changing the embedding dimension requires re-creating the
`chunks.embedding` column and re-indexing.

## Tests

In Docker: `docker compose --profile test run --rm tests`. Without Docker:

```bash
# Python: unit tests run anywhere; DB tests need Postgres 16 + pgvector.
export TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/chatbot_test
export TEST_APP_DATABASE_URL=postgresql://chatbot_app:chatbot_app@localhost:5432/chatbot_test  # non-superuser, for RLS
uv run pytest -q                                            # everything
uv run pytest -q tests/unit           # fast: no database, no network
uv run pytest -q tests/architecture   # dependency rules
uv run ruff check . && uv run ruff format --check .
uv run mypy presentation application domain infrastructure services/chat-api/app services/ingestion-worker/ingestion

# Live Ollama smoke test (optional)
RUN_OLLAMA_TESTS=1 uv run pytest -q -m ollama

# Widget
cd apps/widget && npm test && npm run build

# Demo website (React; the build prerenders every page to static HTML)
cd apps/demo-site && npm test && npm run build

# Retrieval quality gate on an indexed tenant
uv run python evals/retrieval.py --tenant demo-store --golden evals/golden/demo-store.yaml --min-recall 0.85
```

Tenant-isolation tests (must stay at 100%):
`tests/integration/shared/test_rls.py` (RLS on every tenant table, and a catalog check that
each one forces the policy), `tests/integration/knowledge/test_store_db.py` (search filters)
and `tests/presentation/test_http_api.py` (HTTP layer: origin binding, cross-tenant search,
cross-session feedback, conversations private to their visitor).

## Security notes

- Tenant is never read from the request body: it comes from the widget key + `Origin`
  at session creation and from the signed session token afterwards.
- The app's DB role must not be a superuser (superusers bypass RLS).
- Only pages on the tenant's own hosts are indexed: a page that redirects to another host
  is skipped, and a canonical link to another host is ignored (ADR-0009).
- Rate limits count the client's address. Behind a load balancer, set
  `TRUST_PROXY_HEADERS=true` and `TRUSTED_PROXY_HOPS` to the number of proxies in front of
  the API: the client is that many `X-Forwarded-For` entries from the right, so entries a
  client adds itself are never used.
- Errors are JSON `{"detail", "code"}`; an unexpected one is a 500 with code `internal`
  and the `X-Request-ID` to find its logged traceback.
- Logs are JSON with emails, card numbers, phone numbers and bearer tokens redacted.
- Conversation text is stored in Postgres for feedback and evaluation. A retention job
  (e.g. 30 days per tenant) is a Phase 2 item, as is PII redaction before storage.
- The in-memory rate limiter is per process; move it to Redis before running more than
  one API replica.

## Known limitations of this slice

- Monthly message quotas are configured but not enforced yet.
- No reranker; RRF ordering only.
- The `min_similarity` threshold (0.45) is a guess for `bge-m3` and must be calibrated on
  the golden set.
- Ingestion is a CLI (cron-able), not a queue worker; no JS-rendering fallback yet.
- No Alembic migrations yet: `schema.sql` is idempotent and applied by `ingestion init-db`.
