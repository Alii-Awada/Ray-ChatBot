"""Ingestion entry point: ``python -m ingestion {init-db,crawl,index-html}``.

The composition root: reads settings and runs the presentation layer's command line on an
``IngestionService`` built by the infrastructure container.

Phase 1 runs ingestion as a CLI/cron job. Arq/Celery workers come with multi-tenancy.
"""

from __future__ import annotations

import sys

from infrastructure.configuration.settings import IngestSettings
from infrastructure.dependency_injection.ingestion import build_ingestion_service
from infrastructure.shared.logging import configure_logging
from presentation.cli.ingestion import run_cli


def main(argv: list[str] | None = None) -> int:
    settings = IngestSettings()
    configure_logging(settings.log_level)  # JSON with PII redaction, like the API
    return run_cli(argv, build_ingestion_service(settings))


if __name__ == "__main__":
    sys.exit(main())
