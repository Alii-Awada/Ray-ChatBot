"""Adapters both containers build the same way, from the settings both processes share."""

from __future__ import annotations

from infrastructure.configuration.settings import CommonSettings
from infrastructure.llm.ollama import OllamaClient, OllamaEmbedder
from infrastructure.shared.database import Database


def build_database(settings: CommonSettings, dsn: str | None) -> Database:
    """The app-role pool (not connected yet). RLS applies: the role must not be a superuser."""
    if not dsn:
        raise ValueError("DATABASE_URL (the app-role DSN) is not set")
    return Database(dsn, max_size=settings.db_pool_max)


def build_ollama(settings: CommonSettings, *, think: bool | None = None) -> OllamaClient:
    return OllamaClient(
        settings.ollama_base_url,
        timeout_s=settings.ollama_timeout_s,
        keep_alive=settings.ollama_keep_alive,
        think=think,
    )


def build_embedder(settings: CommonSettings, ollama: OllamaClient) -> OllamaEmbedder:
    return OllamaEmbedder(ollama, settings.ollama_embed_model)
