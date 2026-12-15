# One image for the chat API, the ingestion worker and the test runner (one uv workspace).
# Build context is the repo root.
#   runtime target: chat-api / migrate / ingest      test target: pytest + ruff
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /app

# Dependency layer first, so code edits don't reinstall packages.
COPY pyproject.toml uv.lock ./
COPY services/chat-api/pyproject.toml services/chat-api/
COPY services/ingestion-worker/pyproject.toml services/ingestion-worker/

# ---------------------------------------------------------------------------------------
FROM base AS runtime
RUN uv sync --frozen --no-dev --all-packages --no-install-workspace
COPY presentation presentation
COPY application application
COPY domain domain
COPY infrastructure infrastructure
COPY services services
RUN uv sync --frozen --no-dev --all-packages
COPY tenants tenants
RUN useradd --system --uid 10001 app
USER app
ENV PATH="/app/.venv/bin:$PATH" TENANT_MANIFEST_DIR=/app/tenants
WORKDIR /app/services/chat-api
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz')"
CMD ["uvicorn", "--factory", "app.main:app_factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

# ---------------------------------------------------------------------------------------
FROM base AS test
RUN uv sync --frozen --no-install-workspace
COPY . .
RUN uv sync --frozen
ENV PATH="/app/.venv/bin:$PATH"
CMD ["sh", "-c", "ruff check . && ruff format --check . && pytest -q -rs"]
