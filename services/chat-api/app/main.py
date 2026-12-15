"""Chat API entry point (``uvicorn --factory app.main:app_factory``).

The composition root: reads settings, configures logging, and hands the presentation
layer's app factory the infrastructure container that builds its services.
"""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager

from fastapi import FastAPI

from infrastructure.configuration import get_settings
from infrastructure.dependency_injection import chat_api_services
from infrastructure.shared import configure_logging
from presentation.http import HttpServices, create_app


def app_factory() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    def services() -> AbstractAsyncContextManager[HttpServices]:
        # The return type is how the presentation layer sees the services, so mypy checks
        # here that AppServices satisfies HttpServices.
        return chat_api_services(settings)

    return create_app(services, docs_enabled=settings.environment == "dev")
