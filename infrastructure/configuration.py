"""Runtime configuration from environment variables (12-factor). No secrets in code.

``Settings`` configures the chat API, ``IngestSettings`` the ingestion CLI; what both need
(database, Ollama, embeddings, logging) is declared once in ``CommonSettings``.

Runtime settings, read from environment variables (12-factor).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from domain.tenancy import MIN_SECRET_CHARS


# ---- settings ----------------------------------------------------------------------------------
class CommonSettings(BaseSettings):
    """Settings both processes read. No credentials have defaults in code."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_parse_none_str="none"
    )

    log_level: str = "INFO"

    db_pool_max: int = 10

    # --- public address of the demo site; fills ${BASE_URL} in the tenant manifests ---
    base_url: str = "http://localhost:8080"

    # --- Ollama ---
    ollama_base_url: str = "http://localhost:11434"
    ollama_embed_model: str = "bge-m3"
    ollama_keep_alive: str = "30m"
    ollama_timeout_s: float = 120.0

    @field_validator("base_url")
    @classmethod
    def _base_url(cls, v: str) -> str:
        parts = urlsplit(v.strip())
        if parts.scheme not in {"http", "https"} or not parts.netloc:
            raise ValueError("BASE_URL must be an http(s) URL, e.g. http://localhost:8080")
        if parts.path not in {"", "/"} or parts.query or parts.fragment:
            raise ValueError("BASE_URL must be scheme://host[:port], without a path")
        return f"{parts.scheme}://{parts.netloc}"

    def manifest_variables(self) -> dict[str, str]:
        """Values for ``${NAME}`` placeholders in the tenant manifests."""
        return {"BASE_URL": self.base_url}


class Settings(CommonSettings):
    """Chat API settings."""

    # --- service ---
    environment: str = "dev"
    trust_proxy_headers: bool = Field(
        default=False, description="use X-Forwarded-For for client IP (only behind a trusted LB)"
    )
    trusted_proxy_hops: int = Field(
        default=1,
        ge=1,
        description="proxies in front of the API that append to X-Forwarded-For; the client is "
        "that many entries from the right",
    )

    # --- database (app role, never a superuser: RLS must apply) ---
    database_url: str

    # --- tenancy & sessions ---
    tenant_manifest_dir: Path = Path("tenants")
    session_secret: SecretStr = Field(min_length=MIN_SECRET_CHARS)
    session_ttl_s: int = Field(default=1800, ge=60, le=86_400)

    # --- LLM gateway ---
    ollama_chat_model: str = "qwen3:8b"
    ollama_chat_model_small: str | None = None  # defaults to ollama_chat_model
    ollama_chat_model_large: str | None = None  # defaults to ollama_chat_model
    ollama_fallback_model: str | None = None  # tried if the primary fails before output
    ollama_think: bool | None = Field(
        default=False,
        description="send Ollama's 'think' flag; False keeps reasoning models fast. "
        "Set OLLAMA_THINK=none for models that reject the flag.",
    )
    llm_hard_max_output_tokens: int = 1024

    # --- orchestration ---
    max_tool_rounds: int = Field(default=3, ge=1, le=6)
    max_tool_calls_per_round: int = Field(default=4, ge=1, le=8)
    history_turns: int = Field(default=6, ge=0, le=20)
    max_message_chars: int = Field(default=2000, ge=100, le=8000)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


class IngestSettings(CommonSettings):
    """Ingestion CLI settings."""

    database_url: str | None = Field(
        default=None, description="app-role DSN; required by crawl and index-html"
    )
    database_owner_url: str | None = Field(
        default=None, description="owner/superuser DSN; required by init-db (schema + RLS)"
    )
    db_app_role: str = "chatbot_app"
    embedding_dim: int = 1024
    crawl_concurrency: int = Field(default=4, ge=1, le=32)
    crawl_max_pages: int = 2000
