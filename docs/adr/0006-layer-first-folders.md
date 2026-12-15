# ADR-0006: One folder per layer

Status: accepted · Date: 2026-12-03 · Refines: ADR-0004 (folder layout only) · Extended by ADR-0007 (strict direction, DI in infrastructure, tests by boundary) · Folder location superseded by ADR-0008 (layers at the repository root)

## Context
ADR-0004 grouped the core by bounded context first (`chatbot/<context>/<layer>/`), and the
presentation layer lived in the chat API service (`app/interfaces/http`) and the ingestion
worker's `__main__.py`, mixed with their composition roots. The four layers
(presentation, application, domain, infrastructure) were real in the import rules, but no
folder corresponded to a whole layer, so a layer could not be read, owned or changed as one
unit.

## Decision
- `packages/chatbot-core/chatbot/` has exactly four top-level folders, one per layer, each
  with one responsibility:
  - `presentation/`: user interaction and input collection. `http/` is the FastAPI REST +
    SSE API (routers, DTOs, session auth, error mapping, and the `HttpServices` protocol it
    depends on); `cli/` is the ingestion command line (`IngestionBackend` protocol).
  - `application/`: orchestration of workflows and use cases, plus application ports.
  - `domain/`: entities, aggregates, value objects, validators, domain events and ports.
  - `infrastructure/`: repositories, Postgres/pgvector, Ollama, crawler, JWT, YAML,
    logging, the in-memory rate limiter.
- Inside each layer, modules are grouped by the ADR-0004 bounded contexts, so module paths
  are `chatbot.<layer>.<context>.<module>`.
- Services hold only composition roots: `services/chat-api/app/{main,bootstrap,config}.py`
  and `services/ingestion-worker/ingestion/__main__.py`. They are the only code that names
  infrastructure adapters.
- FastAPI is the optional `chatbot-core[http]` extra, installed by the chat API, so the
  ingestion worker does not pull in the web framework.
- `tests/test_architecture.py` enforces: only the four layer folders under `chatbot/`;
  domain → domain; application → domain, application; infrastructure → domain,
  application, infrastructure; presentation → domain, application, presentation (never
  infrastructure); I/O libraries only in infrastructure (FastAPI also in presentation); no
  relative imports; services contain only composition-root modules.

## Consequences
- A layer can be modified independently: changing the HTTP API touches only
  `presentation/http`; swapping an adapter touches only `infrastructure/` and a
  composition root; business rules change only in `domain/`.
- One context's code is spread over up to four folders (`*/conversation/`). The context
  name is the second path segment everywhere, so it is still found by one glob.
- Behaviour is unchanged; tests stay under `packages/chatbot-core/tests/<context>/` and the
  API tests under `services/chat-api/tests/`.
