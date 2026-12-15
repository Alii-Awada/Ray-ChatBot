# ADR-0007: Strict layer direction, dependency injection in infrastructure, tests by boundary

Status: accepted · Date: 2026-12-03 · Builds on: ADR-0006

## Context
After ADR-0006 every module sat in one of the four layer folders, but an audit against the
target architecture (Presentation → Application → Domain ← Infrastructure) found:

1. **Presentation imported Domain.** `http/errors.py` mapped domain exception types,
   `http/dependencies.py` used `SessionClaims` and `User`, and the ingestion CLI used
   `TenantManifest` and `FetchedPage` and built pages itself.
2. **Components outside the four layers.** The services held the dependency wiring
   (`app/bootstrap.py`), the settings (`app/config.py`), the FastAPI app factory with its
   CORS/request-id middleware (`app/main.py`) and the ingestion adapter wiring
   (`ingestion/__main__.py`).
3. **Tests were grouped by context**, not by kind (unit, integration, presentation,
   architecture), and the API tests lived in `services/chat-api/tests/`.
4. **Information leak.** Another visitor's conversation answered 404 with a different body
   ("conversation not found") from a missing one ("not found"), so ids could be probed,
   contrary to the stated intent.

## Decision
- **Presentation → Application only** (enforced). The application layer is the contract
  presentation consumes:
  - Use cases translate domain errors at their boundary (`translates_domain_errors` in
    `application/conversation/errors.py`): access denied → `ConversationNotFound`, archived →
    `ConversationArchived`, invalid transition → `InvalidState`, invariant → `RuleViolated`,
    other rule → `Conflict`. `http/errors.py` maps only application errors; HTTP codes and
    `code` values are unchanged.
  - `AuthenticateSession` returns an `AuthenticatedSession` DTO; `FixedUser.visitor()` builds
    the current visitor.
  - `IngestionService` (application) owns the ingestion workflows (prepare storage, crawl,
    index local pages, building page URLs) behind the ports `ManifestSource`,
    `SchemaInstaller` and a pipeline provider. The CLI parses arguments, reads files and
    prints the report.
- **Dependency injection lives in infrastructure.** `infrastructure/dependency_injection/`
  holds one container per process (`chat_api.py`, `ingestion.py`); `infrastructure/
  configuration/settings.py` holds the environment settings. New adapters
  `YamlManifestSource` and `PgSchemaInstaller` implement the new ports.
- **The app factory and middleware live in presentation** (`http/app.py`,
  `http/middleware.py`). `create_app` takes a provider of `HttpServices`; the caller decides
  how they are built and closed (`chat_api_services` in production, `provided_services` in
  tests).
- **Services keep only entry points**: `app/main.py` (`app_factory` for uvicorn) and
  `ingestion/__main__.py`. They are the only code that joins dependency injection to
  presentation, and the place where mypy checks `AppServices` against `HttpServices`.
- **Tests by boundary**: `tests/unit`, `tests/integration`, `tests/presentation`,
  `tests/architecture` under `packages/chatbot-core/`.
- **Deliberate exceptions**, kept to avoid needless complexity: the domain uses pydantic as a
  validation library (`TenantManifest`, skill argument schemas); built-in skills, which
  query the knowledge base, live in infrastructure.

## Consequences
- 404 bodies for another visitor's conversation and for a missing one are now identical
  (fixes item 4; asserted in `tests/presentation/test_http_api.py`).
- Code that caught domain errors from use cases must catch the application errors. Inside
  the core only the tests did.
- Public interfaces are unchanged: HTTP API, `uvicorn --factory app.main:app_factory`,
  `python -m ingestion ...`, environment variables.
- `pydantic-settings` moved into `chatbot-core`'s dependencies.
