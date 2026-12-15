"""FastAPI application factory for the chat API.

The app depends only on ``HttpServices``. Who builds those services, and how long they
live, is decided by the caller: the composition root passes its dependency-injection
container, tests pass ready-made services with ``provided_services``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI

from presentation.http import conversations, routes
from presentation.http.errors import register_exception_handlers
from presentation.http.middleware import context_and_cors
from presentation.http.services import HttpServices

# Opens the services for the app's lifetime (startup to shutdown).
ServicesProvider = Callable[[], AbstractAsyncContextManager[HttpServices]]


def provided_services(services: HttpServices) -> ServicesProvider:
    """Services the caller already owns; the app neither builds nor closes them."""

    @asynccontextmanager
    async def provide() -> AsyncIterator[HttpServices]:
        yield services

    return provide


def create_app(services: ServicesProvider, *, docs_enabled: bool = False) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with services() as svc:
            app.state.services = svc
            yield

    app = FastAPI(
        title="Chatbot Chat API",
        version="0.2.0",
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url=None,
    )
    app.middleware("http")(context_and_cors)
    register_exception_handlers(app)
    app.include_router(routes.router)
    app.include_router(conversations.router)
    return app
