# ADR-0004: Domain-driven design with layered bounded contexts

Status: accepted · Date: 2026-11-30 · Folder layout refined by ADR-0006 (one folder per layer)

## Context
Phase 1 shipped as five technical packages (`manifest-schema`, `skills-sdk`, `skills`,
`llm-gateway`, `rag-core`) plus business logic inside the services. The knowledge graph
showed the dependency direction was not controlled: the conversation store imported the
orchestrator, the orchestrator and ingestion pipeline depended on concrete adapters
(pgvector store, crawler, HTML cleaner), and tenant resolution loaded YAML itself.

## Decision
- One core package, `packages/chatbot-core/chatbot/`, split into bounded contexts:
  `tenancy`, `conversation`, `knowledge`, `skills`, `llm`, plus a `shared` kernel for the
  database (RLS `tenant_tx`) and logging.
- Each context has three layers: `domain` (models, policies, ports as `Protocol`s),
  `application` (use cases: run a turn, index a site, retrieve, route LLM calls, resolve a
  tenant) and `infrastructure` (adapters: Postgres, pgvector, Ollama, httpx crawler,
  BeautifulSoup cleaner, YAML, JWT, built-in skills).
- Dependency rule: domain → domain only, with no I/O libraries; application → domain and
  application; infrastructure → anything in the core. The core never imports a delivery
  layer. `tests/test_architecture.py` enforces this in CI.
- Services are delivery layers only. `chat-api` has `interfaces/http` (routes, rate
  limiter), `config.py` and `bootstrap.py`, the composition root that wires adapters into
  use cases. `ingestion-worker` is a CLI that wires the indexing use case.
- No framework (LangChain, LlamaIndex) is introduced; ADR-0001 to 0003 stand.

## Consequences
- Swapping an adapter (Redis, another vector store, `trafilatura`, another LLM provider)
  touches only infrastructure and `bootstrap.py`.
- One package to version and install; the skill entry points moved to
  `packages/chatbot-core/pyproject.toml`.
- Behaviour is unchanged: the same tests (moved under `packages/chatbot-core/tests/<context>/`)
  pass, including the tenant-isolation suites.
