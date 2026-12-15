# ADR-0008: The four layers are top-level folders of the repository

Status: accepted · Date: 2026-12-03 · Supersedes: ADR-0006 (folder location only) · Keeps: ADR-0007

## Context
ADR-0006 put one folder per layer inside the core package, at
`packages/chatbot-core/chatbot/{presentation,application,domain,infrastructure}`. The layering
was real and enforced, but it was three levels deep: opening the repository showed `packages/`,
`services/`, `apps/` and so on, not the architecture. The team asked for the four layers to be
the first thing visible at the repository root.

## Decision
- `presentation/`, `application/`, `domain/` and `infrastructure/` are top-level folders of
  the repository and top-level Python packages. Imports drop the `chatbot.` prefix:
  `domain.conversation.conversation`, `infrastructure.shared.database`, and so on.
- The root `pyproject.toml` is the core package (`chatbot-platform`, wheel packages = the four
  layers, extra `http` for FastAPI) and the uv workspace root. `packages/` is gone. The
  services list only what they add on top of it (`uvicorn` for the chat API).
- The process entry points stay in `services/chat-api` and `services/ingestion-worker` as
  workspace members depending on `chatbot-platform`. The root lists them in its `dev`
  dependency group (not its runtime dependencies, which would be a cycle); the Docker runtime
  image installs them with `uv sync --all-packages`.
- Tests live in root `tests/{unit,integration,presentation,architecture}`. Shared test doubles
  moved to `tests/support/` and are imported as `tests.support.fakes` / `tests.support.memory`.
  `tests/` itself is never put on `sys.path`, because `tests/presentation` would then shadow
  the `presentation` package.
- `tests/architecture/test_architecture.py` now asserts that the repository root holds no
  Python package besides the four layers, and keeps every rule of ADR-0007. It also bans
  stdlib I/O and runtime code loading (`importlib`, `subprocess`, `socket`, `sqlite3`,
  `urllib.request`, `http.client`) outside infrastructure.
- Skill plugin discovery is removed. The `chatbot.skills` entry points and
  `load_entry_point_skills` (first found in the application layer, which the new rule above
  forbids) were never used at runtime: `build_services` registers the built-in skills
  explicitly, so the skills were listed twice and an installed external skill package would
  have been silently ignored. `build_services` is now the only list of skills; if third-party
  skill packages are ever needed, discovery belongs in infrastructure and must feed that list.
- `domain.llm.types.EmbeddingProvider` is removed: unused, and identical to the
  `domain.knowledge.retrieval.Embedder` port that the code uses.

## Consequences
- The architecture is visible on opening the repository; layer folders map 1:1 to the
  Presentation / Application / Domain / Infrastructure diagram.
- The layer names are generic top-level module names. They are fine inside this application's
  own environment, but the core is not meant to be installed next to other code that ships
  packages with the same names.
- Every import changed once (mechanical rename, no behaviour change); tooling paths (mypy, CI,
  Dockerfile, `chatbot.ps1 dev` reload dirs) list the four folders instead of `packages/`.

## Amendment (2026-12-14): one module per layer and context
- Each `<layer>/<context>/` package became one module, `<layer>/<context>.py` (for example
  `domain/conversation.py`); `presentation/http.py`, `presentation/cli.py`,
  `infrastructure/configuration.py` and `infrastructure/dependency_injection.py` likewise.
  The core went from 104 Python files to 28. The former files are kept as sections of their
  module (`# ---- <name> ----`), listed in the module docstring, in dependency order.
- Imports read `from <layer>.<context> import X`. The layer and context rules are unchanged,
  because the architecture test already worked at `layer.context` granularity; a new test
  requires exactly one module per context in each layer and no subpackages.
- Three clashing names were renamed during the merge (the conversation loggers, the two HTTP
  routers, the two `_ERRORS` maps). `schema.sql` moved to `infrastructure/schema.sql`.
- Module paths in the earlier ADRs (0001 to 0010) describe the layout of their time.
